---
id: "tr-neb-05"
title: "Kubernetes, Terraform and PromQL practice"
sidebar_label: "5. Kubernetes, Terraform, PromQL"
sidebar_position: 5
description: "Interview practice for the Nebius SRE round: Kubernetes failure drills for GPU platforms, Terraform for resilient GPU clusters, and PromQL, Grafana and tracing traps, with basics, failure tables and six console practice cases."
---

# Kubernetes, Terraform and PromQL practice

This chapter is the interview-practice version of three topics for the Nebius console and system design rounds. Part 1 covers Kubernetes failure drills for GPU platforms. Part 2 covers Terraform for resilient GPU clusters, including a short section on Terraform in an interview. Part 3 covers PromQL, Grafana and tracing, the query traps that hide problems on a dashboard.

Each part starts with basics for a beginner. Each part then gives the theory, the interview depth, the worked scenarios and the drill questions. Each part ends with a table of common failures. The chapter ends with six console practice cases in the style of the round.

Where the material came from. The source notes were written as a study guide, and some of the code they mention is not part of this chapter. Where a code block appears here, it is copied from the source. The numbers in the drills are teaching data made up to make a pattern easy to read. The mechanisms and field names come from the books and the official documentation named in the text.

## Part 1. Kubernetes failure drills for GPU platforms

### Basics before you start

In simple words, Kubernetes is a system that runs containers on many machines. A container is a packaged program with its own files and settings. Kubernetes decides where each container runs, starts it, watches it and restarts it when it fails. On a GPU platform, some of the machines have graphics cards (GPUs) that a model server needs.

Some terms come up again and again in this part.

- Cluster. A set of machines that Kubernetes manages as one system.
- Node. One machine in the cluster.
- Pod. The smallest unit Kubernetes runs. A pod holds one or more containers that share a network address.
- Control plane. The parts that make decisions for the cluster. They include the API server, the scheduler, the controllers and etcd.
- API server. The front door of the cluster. Every kubectl command talks to it. kubectl is the command-line tool for Kubernetes.
- etcd. The key-value store that holds the cluster state.
- Scheduler. The control plane part that picks a node for each new pod.
- kubelet. The agent on each node. It starts containers, probes them and reports back.
- Deployment and ReplicaSet. A Deployment keeps a set of identical pods running and handles updates. It uses a ReplicaSet to keep the right number of pods.
- Label and selector. A label is a key and value tag on an object. A selector picks objects by their labels.
- Service. A stable name and address that sends traffic to a set of pods.
- EndpointSlice. The list of pod addresses behind a Service.
- Readiness probe. A check that decides whether a pod may receive traffic.
- Liveness probe. A check that decides whether a container must be restarted.
- Requests and limits. A request is what the scheduler reserves for a container. A limit is the most the container may use.
- Taint and toleration. A taint repels pods from a node. A toleration is a pod's permission to land on a tainted node.
- PodDisruptionBudget (PDB). A rule that says how many pods may be taken down at once for planned work.
- HPA, the Horizontal Pod Autoscaler. A controller that changes the number of replicas based on a metric.
- Device plugin. A small program on a node that tells the kubelet about special hardware, such as GPUs.
- Lease. A small object that each node renews to show it is alive.
- Admission webhook. A service that the API server calls before it saves an object.
- Cordon and drain. Cordon marks a node so it accepts no new pods. Drain cordons the node and then evicts the pods on it.

A tiny example: `kubectl get pod` prints a line such as `llm-gpu-7d9f  0/1  Pending  0  10m`. The word Pending in the STATUS column says the scheduler has not placed the pod on a node yet.

### What the interviewer is testing

An interviewer says "a pod has been Pending for ten minutes, the user is waiting, go". Picture the moment: the screen share is on, the clock is running, and a real user is watching a spinner somewhere. Kubernetes is the first required skill in the Nebius Senior SRE posting, and it is the platform under every inference endpoint. One candidate reported a 30-minute incident stage in an Amsterdam loop. Nebius has not published which platform that stage uses, so prepare for a Kubernetes flavour.

The official interview page lists troubleshooting, debugging, practical console tasks and "say your reasoning aloud". Read those phrases as instructions to the candidate, not as labels. The posting adds Kubernetes autoscaling tuned for GPU efficiency, incident remediation with runbooks, and debugging from kernel to application.

This part gives you a fixed order of commands and twelve drills you can rehearse. The fixed order is what keeps you steady when the clock runs. The incident method itself is covered in the incident topic of this book.

A realistic question: "The deploy finished an hour ago. One inference pod has restarted forty times. Another is Pending. A node drain is stuck. Which do you look at first, and why?"

The question names several symptoms at once. A good candidate does not chase all of them. Sort the symptoms by who is hurt first, and say that sorting out loud, because the sorting is the part the interviewer wants to hear.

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

#### 4. How to run a drill from this chapter

Picture a partner sitting across from you with the table of answers, reading one row at a time. Each drill below has the same shape. The interviewer states the symptom. You ask questions, and the partner reads the matching row of the table. Then you name the root cause, the fix and the line about prevention. The numbers inside the tables are invented teaching data. The mechanisms and field names come from the books and the Kubernetes documentation.

The drills in this part avoid the causes used in the other practice sets. Those sets cover DNS ndots multiplication, an etcd fsync stall and a bad config push. The ndots setting makes each name lookup try several names. A drill is a rehearsal of one failure. Where a topic overlaps, you get a different cause. The reason is simple. If you rehearse the same cause twice, the second run tests your memory and not your method.

Think of the triage helper script as a practice partner. You paste the output you would have seen, and it ranks the likely causes the way a tired colleague would. The helper turns the text of `describe` and `get events` into ranked causes. It is a study aid. It reads text you paste and never talks to a cluster, so it cannot tell you what is true on your system. The helper script itself is not included in this chapter.

This habit is the one most candidates skip. Before every drill, say the layer you suspect and the one command that would disprove it. A suspicion you can disprove is useful. A suspicion you cannot test is a guess, and the interviewer will hear the difference.

### How to answer out loud

#### "A GPU pod is Pending. Walk me through it."

Start the answer with the sentence the interviewer can hear first. Say: "Pending means the scheduler has not placed it, so I read the scheduler's reason in the pod events." Then run `kubectl describe pod` and read the FailedScheduling line, which is the scheduler's own reason. State the three outcomes. Insufficient `nvidia.com/gpu` means no node has a free GPU in its Allocatable. Allocatable is the part of a node's capacity that is free for pods to use. Untolerated taint means the pod needs a toleration. A selector mismatch means labels.

Follow up with the next branch. If Allocatable is zero on a node that has GPUs, the device plugin is the suspect. If a ResourceQuota is hit, the pod never exists, because the API server returns 403 and the ReplicaSet records the failure. A ResourceQuota is a namespace limit on how much a group of objects may use.

#### "A pod restarts every few minutes. OOM or probe?"

Imagine the interviewer asks while the pod restarts in front of you. Say: "I read `Last State` from `describe`." The two causes look alike from the outside, because both restart the container. What differs is who pulled the trigger. OOMKilled with the memory limit is a kernel kill. OOM means out of memory. A liveness failure shows `Unhealthy` and `Killing` events with no OOMKilled. Then name the fix for each. A limit, a leak or a batch size for memory. A startup probe or a longer failure window for slow loading.

#### "A node is NotReady. What happens to its pods?"

A node goes NotReady in the middle of the afternoon, and several pods on it stop answering. Say: "No heartbeat on the Lease turns Ready to Unknown, the node gets unreachable taints, and by default the node controller waits five minutes before it evicts." A heartbeat is the regular sign of life that a node sends. Add the rate limits and the zone rule. Say that you first find out whether it is the machine, the kubelet or the network, and you protect capacity before you fix the cause.

#### "How do you upgrade GPU nodes without an outage?"

Picture a GPU upgrade that must not drop serving capacity. Say: "One node at a time, with a PDB that allows one disruption, and a check that the device plugin is back and Allocatable is restored before the next node." The kubeadm page says a minor kubelet upgrade requires draining first, and drain needs `--ignore-daemonsets`. A DaemonSet is a controller that runs one copy of a pod on each node, and `--ignore-daemonsets` tells drain to leave those copies alone. Name the two traps. A PDB set to zero allowed disruptions blocks drain forever. A missing plugin after the upgrade leaves the node advertising zero GPUs.

#### "An admission webhook is down and nothing deploys."

An admission webhook is a small service that the API server calls before it saves an object. When it is down, every create request that matches it can fail. Say: "I identify the webhook from the error text, then I decide whether it fails open or closed, and I narrow or relax it. I do not delete a security control without saying so." Fail open means the request is allowed when the webhook cannot answer. Fail closed means the request is refused. Cover scope, timeout and self-deadlock.

### Worked scenarios

Picture the interviewer sliding a page across the table, with one drill on it. The brief for this chapter asks for twelve drills, so this section is longer than the usual two to four scenarios. Each drill is a short reveal table. You ask for a row, the partner reads it, and then you give the root cause, the fix, and the line to say about prevention.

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

Other branches to name: If Allocatable is zero on a GPU node, the plugin is missing, see drill 10. If the message says Insufficient on all nodes, the GPUs are all requested. Because a GPU is a whole unit and a container asks for whole units, a four-GPU pod can fail while eight GPUs are free in total, scattered one or two per node. That fragmentation point is my reasoning from whole-unit allocation. For a hard quota, the Kubernetes quota page says a quota on an extended resource uses the `requests.` prefix, for example `requests.nvidia.com/gpu: 4`, and a violation gives 403 Forbidden at creation, so no Pod exists to be Pending.

Prevention line: "Every GPU workload template carries the toleration, and a pre-merge check runs the manifest against a node-pool description."

Notice what this line does. It moves the check to the merge request, before a pod ever reaches a node, so the mistake costs a review comment and not an outage.

#### Drill 2: ImagePullBackOff on a huge model image

Opening line: "A new replica of the 40 GB engine image sits in ImagePullBackOff on three of ten new nodes. Go."

Notice the word "new". The new nodes are the clue, because the older nodes pulled the same image without trouble.

| Ask about | The interviewer says |
|---|---|
| Pod events | `Pulling image "registry.example/llm-server:v3"`, then `Error: ErrImagePull`, then `Back-off pulling image`. |
| Which nodes | The three nodes in a newly added pool. The other seven pulled it fine yesterday. |
| Image name and tag | Correct. The tag exists. |
| Pull secret | The new pool's service account has no `imagePullSecrets`. The old pool has node-level registry credentials. |
| Registry reachability | From a new node, the registry host times out on port 443. Egress rules for the new subnet are missing. |
| Pull time on old nodes | About nine minutes for a cold node. |

The table places the failure at the pull step, and the one difference is the pool. A difference that lines up with one pool is the first thing to check.

Root cause: The new pool cannot reach or authenticate to the registry. The Kubernetes images page says `ImagePullBackOff` appears for reasons such as an invalid image name or a private registry without an `imagePullSecret`, and that the delay rises until a limit of 300 seconds. A delay that keeps growing is the kubelet backing off, so the fix is in the network or the credential, not in the retry.

Fix: Fix the egress rule or the secret, then delete the stuck pods so the next pull attempt happens now, not at the back-off ceiling. For the size problem, move the pull off the critical path. Bake the image into the node image or pre-pull it with a DaemonSet. The images page says pre-pulling works if you control node configuration and does not work reliably if a provider replaces nodes for you, so check which kind of pool you have before you promise it.

Prevention line: "Cold start is a capacity number. I measure image pull time per pool and I never scale into a pool that has not pulled the image."

The line turns a vague worry into a number you can track. Pull time per pool is something you can graph, and a pool that has not pulled the image is a pool you should not scale into.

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

#### Drill 4: A node goes NotReady

Opening line: "`kube-worker-1` went NotReady twelve minutes ago. Eight inference pods ran there. Go."

Treat the word "ago" as a clock. The eviction timer has already been running for part of that time, so ask first how long the node has been silent.

| Ask about | The interviewer says |
|---|---|
| `get nodes` | `kube-worker-1 NotReady`. The other nodes are Ready. |
| Node Conditions | `Ready Unknown`, reason `NodeStatusUnknown`, message `Kubelet stopped posting node status.` |
| Taints | `node.kubernetes.io/unreachable:NoExecute` and `...:NoSchedule`. |
| The machine | The cloud console shows the VM running. SSH hangs. |
| Console log | Kernel messages about the filesystem going read-only. |
| Pods | Still listed as Running on the dead node. After five minutes they turned Terminating and new pods started elsewhere. |

The table separates the node's own report from the state of the machine. Those two can disagree, and the disagreement is the clue that the kubelet, not the machine, has stopped.

Root cause: The node stopped sending heartbeats. The Kubernetes nodes page says each node has a Lease, the node controller sets Ready to Unknown when a node is unreachable, and by default waits 5 minutes before it submits the first eviction. The sample describe in the Kubernetes cluster-debugging page matches this output, so you can compare your own output against it line by line.

Fix: Order matters. First confirm replacement capacity exists, because eight pods are rescheduling onto nine nodes. Then recover or replace the node. If it is only the kubelet, read `systemctl status kubelet` and `journalctl -xeu kubelet`. If the machine is damaged, drain what you can, delete the node object, and let the autoscaler add one. Deleting the node object too early throws away the evidence you still need, so read the logs before you delete anything.

What limits the blast radius: The nodes page says evictions are rate limited to `--node-eviction-rate`, default 0.1 per second, and that when at least 55 percent of nodes in a zone are unhealthy the rate drops, and on a cluster of 50 nodes or fewer evictions stop. A partitioned zone does not trigger a mass reschedule. A network partition is a split where some machines cannot reach the others. That is the reason a network split does not turn into a storm of moved pods.

Prevention line: "I alert on Ready not true for longer than the eviction delay, and I keep N+1 GPU capacity so a node loss is a reschedule, not an outage." N+1 means one spare beyond what the load needs.

Notice the link between the alert and the eviction delay. An alert that fires before the delay gives you time to act, and that time is the difference between a reschedule and an outage.

#### Drill 5: Eviction storm

Opening line: "Batch pods keep getting `Evicted` across the GPU pool. Latency on the inference pods is climbing too. Go."

An eviction storm looks like a crash, but it is a memory story. The pods are not failing on their own. The node is asking them to leave, one after another.

| Ask about | The interviewer says |
|---|---|
| `get pods` | Many pods with status `Evicted`. |
| Event text | `The node was low on resource: memory.` |
| Node Conditions | `MemoryPressure True` on four nodes. |
| Node taints | `node.kubernetes.io/memory-pressure` taint appears and disappears. |
| Pod specs | The batch pods request 2Gi and use 14Gi. No limits. |
| Inference pods | Requests equal limits. A few were also evicted. |

The table points at the batch pods, which is the only place where the memory request and the actual usage differ. Start the investigation there.

Root cause: The batch pods use far more memory than they request. The kubelet reclaims memory by evicting. The Kubernetes node-pressure page says the kubelet sets the pod phase to Failed, ignores PodDisruptionBudgets and the termination grace period for hard thresholds, and that a Deployment controller then makes replacements. The replacements land on other nodes and start the same growth, which is the storm.

Eviction order: The page ranks first the pods whose usage exceeds requests, ordered by priority and then by how far over they are. It says the kubelet does not use the QoS class to order eviction, though QoS predicts the order. QoS, quality of service, is the class Kubernetes gives a pod based on its requests and limits. Pods whose requests equal limits are evicted last. They are evicted only if a system daemon exceeds its reservation.

The OOM difference: If memory runs out before the kubelet can reclaim it, the kernel OOM killer picks the victim using `oom_score_adj`, which is -997 for Guaranteed pods. The OOM killer is the kernel part that ends a process to free memory. oom_score_adj is a setting that makes a process more or less likely to be picked. A killed container restarts under the restart policy. An evicted pod does not come back, so the two outcomes need different recovery steps.

Fix: Stop the source first. Cap or reschedule the batch workload, and set requests near true usage. Do not delete the node taints by hand, because they are the kubelet's signal. Default hard thresholds on Linux are memory.available below 100Mi, nodefs.available below 10 percent, imagefs.available below 15 percent, and inodes below 5 percent. A hard threshold is the level at which the kubelet starts evicting right away. nodefs and imagefs are the disks that hold node files and container images. Those thresholds are the line the kubelet watches, so a node that sits close to one of them is already in trouble.

Prevention line: "Requests match real usage, batch and serving pools are separate, and the kubelet has reserved memory for itself."

The three parts of this line are three separate controls: request sizing, pool separation and reserved memory. If one of them slips, the other two still limit the damage.

#### Drill 6: A PDB blocks a drain

Opening line: "We are rolling GPU node upgrades. `kubectl drain` on `gpu-node-2` has hung for thirty minutes. Go."

A hung drain is not a crash. It is a polite refusal, and the question is which rule is refusing.

| Ask about | The interviewer says |
|---|---|
| Drain output | Repeating lines that eviction of a pod `llm-server-...` is being retried. |
| `get pdb` | `llm-server`, MIN AVAILABLE 3, ALLOWED DISRUPTIONS 0. |
| Deployment | `llm-server` has 3 replicas, all Ready. |
| API response | The eviction API returns 429 Too Many Requests. |
| Other pods on node | All DaemonSet pods, already ignored by drain. |
| Who set the PDB | The platform team, copying the replica count. |

The table shows the budget, not the pod, as the blocker. Once you see the budget, the fix is to change the budget, not to force the pod through.

Root cause: `minAvailable` equals the replica count, so zero voluntary evictions are allowed. A voluntary eviction is one that someone asks for, such as drain, as opposed to a failure. The Kubernetes PDB task page says that with `minAvailable` at the replica count, or `maxUnavailable` at 0, "the drain never completes". The eviction API page says a PDB violation returns 429 and kubectl retries until a timeout. So the drain is not stuck on the node. It is waiting on a budget.

Fix: Do not delete the pod directly, because deletion bypasses PDBs and drops serving capacity at once. Change the PDB to `maxUnavailable: 1`, which allows one eviction while the others stay up. Add `unhealthyPodEvictionPolicy: AlwaysAllow`, which the drain page recommends so broken pods can be evicted. Check that the replacement pod becomes Ready before the next eviction, since a 3-replica service has little spare capacity.

A related trap: The eviction API page says it can also return 500 when more than one PDB references one Pod. It also says the API can answer only with 429 or 500 until you intervene when new pods never become Ready. In that case the budget will never clear by waiting, so you have to look at why the replacements are not Ready.

Prevention line: "A PDB for a serving Deployment says maxUnavailable 1, and a pre-upgrade check lists every PDB with zero allowed disruptions."

A PDB line with a number in it is easy to audit. Anyone can list the PDBs and check the allowed disruptions before an upgrade starts.

#### Drill 7: CoreDNS slow for half the lookups

Opening line: "Gateway requests sometimes stall for five seconds, and only on the first call. Pods are healthy. Go."

Half of the lookups being slow is a clue in itself. A problem that hits one replica and not the other points at a single backend, not at the whole service. CoreDNS is the DNS server that runs inside the cluster.

| Ask about | The interviewer says |
|---|---|
| Pattern | About half of lookups are fast and half take five seconds. |
| CoreDNS pods | Two replicas, both Running. One is on a node under heavy CPU pressure. |
| `nslookup kubernetes.default` from a debug pod | Alternates between instant and timing out. |
| Direct query | Asking replica A's pod IP is instant. Asking replica B's pod IP times out. |
| Replica B logs | No errors. Very slow to respond. |
| Change | None. |

The table shows that the failure is intermittent and tied to one replica. Intermittent failures usually point at one backend, so check the backends first.

Root cause: The Service name `kube-dns` spreads queries across its two backends. Networking and Kubernetes, chapter 4, shows the iptables rule for kube-dns with a chain at probability 0.5 to each of two CoreDNS pod IPs. iptables is the Linux packet rule system that routes Service traffic. One backend is slow, so about half of queries are slow. This differs from the ndots drill in the other practice set, where each lookup multiplies into several queries. Here the lookup count stays the same, and only the route is unlucky.

Fix: Use the Kubernetes DNS debugging page order. Run `nslookup kubernetes.default` from a pod. Check `/etc/resolv.conf`, the file that tells a pod which DNS server to ask. List the pods with label `k8s-app=kube-dns` in `kube-system`, the namespace for cluster system components. Read their logs. Confirm the `kube-dns` Service and its EndpointSlice. Then address the unhealthy replica by moving it off the loaded node. Do not remove both replicas at once, because that removes the spare path that is still working.

Prevention line: "CoreDNS replicas spread across nodes with a node-local cache in front. Production Kubernetes, chapter 6, describes NodeLocal DNSCache as a per-node DaemonSet that answers hits locally."

The second half of the line is the check that catches a failure before users do. A lookup that fails in a test is far cheaper than a lookup that fails in production.

#### Drill 8: A Service has no endpoints

Opening line: "The gateway gets connection refused from the `llm-server` Service. All three pods are Running. Go."

Connection refused with healthy pods is the clue that the Service has nothing to send traffic to. Check the endpoints before you check the pods.

| Ask about | The interviewer says |
|---|---|
| `get svc` | `llm-server ClusterIP 10.0.1.175 80/TCP`. |
| EndpointSlices | `kubectl get endpointslices -l kubernetes.io/service-name=llm-server` shows no addresses. |
| Service selector | `app: llm-serv`. |
| Pod labels | `app: llm-server`. |
| Pod Ready | `3/3`. |
| targetPort | Named port `http`, which exists. |

The table lines up the Service selector against the pod labels. A mismatch in one character is a common cause, so compare them character by character.

Root cause: The selector has a typo. The Kubernetes service-debugging page says a control loop evaluates each Service selector and writes the result into EndpointSlices, and that an empty slice means the selector selects nothing. The pods are healthy, but the Service is looking for a label they do not carry.

Fix: Correct the selector. Apply the corrected Service and check that the EndpointSlice fills with addresses before you call the fix done.

The more common variant: If labels match but the slice lists no ready addresses, the cause is readiness. Production Kubernetes, chapter 6, says the Endpoints controller decides readiness from the pod Ready condition. Kubernetes: Up and Running, chapter 7, shows a server leaving the endpoints after three failing readiness checks. Check the readiness probe and its dependency. A probe that calls a downstream service takes every replica out at once when the downstream fails, which is a bad outcome for a healthy pod.

Prevention line: "Selectors and labels come from one template, and a deploy check fails if a Service has no EndpointSlice addresses."

Shared templates are the real fix here. When the label lives in one place, the Service and the pods cannot drift apart.

#### Drill 9: The HPA does not scale

Opening line: "Load doubled. The HPA still shows three replicas. Go."

| Ask about | The interviewer says |
|---|---|
| `describe hpa` | Target shows `<unknown>/70%`. |
| Conditions | The HPA cannot compute a metric. |
| Metrics server | Running. `kubectl top pods` returns values. |
| Container requests | CPU limits set, CPU requests missing. |
| Workload type | GPU inference. CPU is about 40 percent busy while the GPU is saturated. |
| Pending pods | Not applicable, because no scale-out was attempted. |

The table shows an HPA that cannot read its metric. The question is whether the signal exists at all, not whether the scaling rules are right.

Root cause: The HPA computes utilisation as a percentage of the container's CPU request. The Kubernetes HPA page says so. With no request, there is no denominator, so the controller has nothing to compare against. Even with one, CPU is the wrong signal for a GPU server, because the work is on the GPU and the CPU is not the limit on this workload.

Fix: Set requests. Then move the signal. Production Kubernetes, chapter 13, says the Metrics Server provides CPU and memory only and that custom application metrics should be considered for other signals. For inference, queue depth or running requests per replica reflects pressure, as covered in the inference serving topic. The signal you choose should match the work the GPU is actually doing.

Behaviour to know: The HPA page says a 10 percent tolerance applies by default, and downscale uses a 300 second stabilization window. A stabilization window is a delay that stops the scaler from reacting to short swings. Scale-up has none. After scale-up, new GPU pods may still be Pending, which sends you back to drill 1 and to the cluster autoscaler. Kubernetes for Generative AI Solutions, chapter 6, shows Karpenter launching a node in response to a Pending pod with `Insufficient nvidia.com/gpu`. Karpenter is a node provisioner that adds machines for pods that cannot be placed.

Prevention line: "Every HPA has an alert on unknown targets, and inference scales on queue depth, not CPU."

An alert on unknown targets catches the HPA problem while it is still small. A scaler that cannot read its metric has stopped working without telling anyone.

#### Drill 10: Device plugin missing after an upgrade

Opening line: "We upgraded two GPU nodes last night. This morning new GPU pods are Pending on them. Old pods still run. Go."

The old pods still running is a hint. The plugin problem is on the new nodes, not across the whole cluster.

| Ask about | The interviewer says |
|---|---|
| Pod events | `Insufficient nvidia.com/gpu` on the two upgraded nodes. |
| Node Allocatable | `nvidia.com/gpu: 0` on both. The other nodes show 8. |
| Device plugin DaemonSet | Desired 10, ready 8. |
| Missing pods | They are on the two upgraded nodes. |
| Node taints | The upgrade recreated the nodes with the GPU taint. |
| DaemonSet tolerations | None for that taint. |

The table shows the failure only on the upgraded nodes. That narrows the search to the upgrade path, which is the thing that changed.

Root cause: The device plugin pod does not run on the upgraded nodes, so the kubelet never learns about the GPUs. Kubernetes: Up and Running, chapter 11, says a DaemonSet places a copy on each node of a set. The plugin DaemonSet lacks the toleration for the taint the new nodes carry, so the copy never lands. The device-plugins page says the plugin registers over a Unix socket in `/var/lib/kubelet/device-plugins`, and that a new kubelet deletes the existing sockets, so the plugin must notice and register again. A Unix socket is a file that two local programs use to talk to each other.

Fix: Add the toleration to the DaemonSet and watch the pods come up. Check Allocatable before you uncordon. Then check that the plugin re-registers after any kubelet restart. The device-plugins page also says an unhealthy device lowers allocatable and keeps capacity the same, so compare the two numbers. If they disagree, the node has a device problem, not a registration problem.

The upgrade order to say: The kubeadm page drains the node with `kubectl drain <node> --ignore-daemonsets`, upgrades and restarts the kubelet, then uncordons. Uncordon makes the node accept new pods again. Add a gate: do not uncordon until Allocatable shows the GPU count. The gate is the one step that would have caught this incident before the pods went Pending.

Prevention line: "The plugin DaemonSet tolerates every GPU taint, and my upgrade runbook has a step that checks Allocatable before uncordon."

This line names two checks. The toleration is a manifest rule. The Allocatable check is a runbook gate, and both are cheap next to the cost of a silent GPU shortage.

#### Drill 11: etcd is slow after a topology change

Opening line: "kubectl commands take ten seconds. Deploys are slow. Running pods are fine. Go."

The key phrase is "running pods are fine". The control plane is slow, and the data plane is not, so the problem sits in the API layer. The data plane is the part that carries real traffic, such as your running pods.

| Ask about | The interviewer says |
|---|---|
| API latency | Writes are slow, reads are slow. Rising over the last day. |
| etcd members | Three members. One was rebuilt yesterday in another region. |
| Round trip | About 60 ms to the new member. The old three were under 1 ms. |
| Leader | The leader changed twice in the last hour. |
| Disk | Fast local SSD on all members. Latency is fine. |
| Workloads | Serving pods have no dependency on the Kubernetes API. |

The table shows a control plane problem that the serving pods do not feel. Use that split to decide what you can touch safely.

Root cause: A member sits far from the others. Production Kubernetes, chapter 2, says etcd defaults assume one datacenter, that you should test round trips and tune the heartbeat interval and election timeout if you span datacenters, and that it strongly discourages etcd across regions. The heartbeat interval is how often the leader checks in with its members. The election timeout is how long a member waits before it calls for a new leader. The Kubernetes etcd page says resource starvation or slow heartbeats can leave no leader, and then the cluster cannot change state, so no new pods can be scheduled. This differs from the etcd drill in the other practice set, where disk fsync was the cause. fsync is the step where the disk confirms a write is saved.

What still works: The same chapter says that workloads without API dependencies should not suffer, but control of the cluster does. That is why serving continues while deploys hang. It is also why you should not roll the whole control plane at once, because the one thing that still works is the thing you would be disturbing.

Fix: Bring the member back close to the others, or remove it and add one in the same datacenter. Use the member-management commands, one change at a time, and take a snapshot first, as the etcd snapshot topic describes. A snapshot is a saved copy of the etcd data. Do not defragment a live member as a reflex. The Kubernetes etcd page calls defragmentation expensive, so treat it as a planned task, not a first response.

Prevention line: "etcd members stay in one low-latency domain with an odd count, and I alert on leader changes and request latency."

The odd count keeps a clear majority available for leader election. The latency alert is the early warning that the symptoms of this drill are coming back.

#### Drill 12: An admission webhook outage blocks deploys

Opening line: "Every deploy fails. Even the CoreDNS pods cannot restart. Go."

When even the DNS pods cannot restart, the cause is probably a rule that applies to everything, not a bad workload.

| Ask about | The interviewer says |
|---|---|
| Error text | `Internal error occurred: failed calling webhook "defaults.policy.example.com": ... connect: connection refused`. |
| Webhook service | Its Deployment is in `policy-system`, and its pods are down after a node drain. |
| Webhook config | `failurePolicy: Fail`, timeout 30 seconds, no namespace selector. |
| Scope | It matches Pod CREATE in every namespace. |
| Self reference | The webhook's own Deployment is in scope. |
| Why pods are down | The webhook cannot admit its own replacement pods. |

The table shows that the failing component is also the component that must come back. That loop is the core of this drill.

Root cause: A fail-closed webhook with wide scope depends on pods that it must itself admit. The apiserver's own error text is "failed calling webhook %q: %v", and the Kubernetes webhook good-practices page names the deadlock: a webhook that intercepts the resources needed to start its own pods blocks its own recovery. Production Kubernetes, chapter 8, says an unreachable webhook is treated as failing and `failurePolicy` chooses `Ignore` or `Fail`. The loop closes on itself, so nothing new can start.

Fix: The webhook configuration object cannot be blocked by any webhook. The API server source skips webhook configuration objects when it picks API-based webhooks, in the function `isExcludedFromAPIHooks` in the generic webhook plugin, to prevent circular dependencies. So an operator can patch or delete the configuration. Set `failurePolicy: Ignore` and add a `namespaceSelector` that excludes `kube-system` and `policy-system`, as in the fixed manifest. Then restart the webhook pods. Say what you give up. For security-critical webhooks Production Kubernetes calls `Fail` the safest option. Fail open only where that is acceptable and add a controller that audits the result.

Prevention line: "Webhooks get a short timeout, a high-availability Deployment, an exclusion for kube-system and their own namespace, and a staged rollout starting with fail open in a test namespace."

The line lists several controls for webhooks. Each one limits how far a broken webhook can reach, and each one can be checked in the manifest before a deploy.

### Drill questions

Each question below checks one idea from the chapter. Answer it in two or three sentences, and name the object you would read first.

<details><summary>1. Which component owns a pod that is Pending with no node?</summary>

The scheduler. The pod never reached a kubelet. Read the FailedScheduling event in the pod's events.

</details>

<details><summary>2. Why do GPU requests go in `limits`?</summary>

The Kubernetes GPU page says GPUs are specified in limits. A limit alone is used as the request. Both are allowed if equal. A request alone is not allowed.

</details>

<details><summary>3. How do you tell an OOM kill from a liveness kill?</summary>

Read Last State in describe. OOMKilled is a memory-limit kill. A liveness kill shows Unhealthy and Killing events and no OOMKilled.

</details>

<details><summary>4. What are the restart back-off numbers?</summary>

The delay starts at 10 seconds, doubles, and is capped at 300 seconds. It resets after ten minutes of running without problems.

</details>

<details><summary>5. What happens to pods on a node that stops sending heartbeats?</summary>

Ready becomes Unknown, unreachable taints appear, and by default the node controller waits five minutes before it starts evictions. Eviction is rate limited at 0.1 nodes per second by default.

</details>

<details><summary>6. Does node-pressure eviction respect a PDB?</summary>

No. The Kubernetes page says the kubelet does not respect the PDB or the termination grace period for hard thresholds. API-initiated eviction, as used by drain, does respect it.

</details>

<details><summary>7. A drain hangs and the PDB shows ALLOWED DISRUPTIONS 0. What do you change?</summary>

Set maxUnavailable to 1 in place of minAvailable equal to the replica count, and add unhealthyPodEvictionPolicy AlwaysAllow. Do not delete the pods directly, because deletion bypasses the budget.

</details>

<details><summary>8. A Service has pods but no endpoints. Name two causes.</summary>

The selector does not match the pod labels, or the pods are not Ready because the readiness probe fails. The EndpointSlice controller reads the pod Ready condition.

</details>

<details><summary>9. Why can an HPA show unknown for CPU?</summary>

Utilisation is a percentage of the container's CPU request. With no request there is nothing to divide by. The Metrics Server must also be running.

</details>

<details><summary>10. What do you check before uncordoning a GPU node after an upgrade?</summary>

That the device plugin pod is running and the node's Allocatable shows the GPU count. A new kubelet deletes the plugin sockets, so the plugin has to register again.

</details>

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

### Basics before you start

In simple words, Terraform is a tool that describes cloud resources in code and then creates, changes or removes them to match that code. You write files that say "I want a cluster with four GPU nodes". Terraform works out what is different from what exists, and it shows you the changes before it makes them. Infrastructure as code is the name for this way of working. IaC is the short form.

Some terms come up again and again in this part.

- Resource. One thing Terraform manages, such as a cluster, a node pool or a bucket.
- Provider. A plug-in that knows how to talk to one cloud or service. The Nebius provider talks to the Nebius API.
- Data source. A read-only lookup of something that already exists.
- State. A file that records which real object each resource in your code maps to. Terraform's memory of what it built.
- Backend. The place where the state file is kept. A remote backend keeps it in a bucket instead of on your laptop.
- Lock. A marker in the backend that says one run is writing the state now. A lock stops two runs from writing at once.
- Plan. A preview of the changes. Terraform shows what it will add, change or destroy.
- Apply. The step that makes the changes shown in a plan.
- Destroy. Removing an object. A destroy can be a single resource or a whole stack.
- Module. A folder of Terraform code that other folders can call, like a function.
- for_each. A way to create one object per key in a map. Each object gets a stable address.
- Moved block. A line that tells Terraform an object changed its address, so it should not be destroyed and created again.
- Drift. The gap between what the code says and what really exists, often because someone changed the cloud by hand.
- Import. A way to put an existing object under Terraform's management by linking it to a resource address in code.
- Lifecycle block. Settings on a resource that change how Terraform replaces or protects it. prevent_destroy is one of them.

A tiny example: a plan ends with the line `Plan: 0 to add, 0 to change, 1 to destroy.` That single destroy is the line to read first, because it can remove the one object that took the longest to build.

### What the interviewer is testing

An interviewer shares a screen with a Terraform plan on it. The last line says "Plan: 0 to add, 0 to change, 1 to destroy" and the resource is a GPU node pool. They ask: "Do you apply this?" This part serves the system design round and the project deep dive. It also serves the stress round, because "Terraform destroyed something" is a classic incident.

A plan with no adds, no changes and one destroy is one of the most dangerous shapes a change can take. It looks small on the screen, and it can remove the one object that took the longest to build. Before you answer, picture what the destroy line will do to the people who depend on that object.

The official interview page is not the only place the topic appears. The job posting lists "Terraform modules that build resilience into new clusters" and "Terraform/IaC" as required. Read the two phrases together. The first asks for a design, and the second asks whether you can write the code that carries the design out.

Resilience here means three things. The cluster survives failures of its parts. The code survives mistakes by its own engineers. The state, which is Terraform's memory of what exists, survives accidents too.

Nebius has not published how its own SRE team lays out Terraform. What is public is the Terraform provider and the open-source nebius-solutions-library. This part uses both as real examples and labels everything else as reasoning, so you can tell a fact from a design choice when you speak in the room.

A realistic question in the interviewer's voice: "Design the Terraform for a new Kubernetes cluster with GPU node pools. How do you stop one bad change from taking out production, and what do you do when it happens anyway?" Notice that the question has two halves, prevention and recovery. A strong answer covers both, and it does not treat the second half as an afterthought.

### The core ideas

#### 1. A cluster module is an API, and its inputs decide what mistakes are possible

You are about to give your team a module that builds GPU clusters, and other people will call it from their own folders. Every input you expose is a way someone can hurt production. Every input you hide is a way someone is stuck. Terraform Up and Running, chapter 4, says it plainly: the input variables are the API of the module.

So design inputs to make the safe thing easy. The module in this chapter takes a cluster name, a project, a subnet, a pinned Kubernetes version, and a map of node pools. The map key is a short stable name such as `gpu`. Validation rules reject a floating version, a pool with both a fixed size and an autoscaling range, and an upgrade strategy that can never move. Those rules run at plan time, before any API call, so a bad value fails on a laptop and not in a cloud account.

The module is small on purpose. *Terraform Up and Running* argues, in its chapter on production-grade Terraform code, that large modules are slow, insecure, risky and hard to review. A plan of several thousand lines means nobody reads the one red line. The chapter on reusable modules adds that a module should prefer separate resources over inline blocks, so callers can extend it from outside.

Outputs are the second half of the API. Other stacks consume `cluster_id` and `node_group_ids`, so changing an output name is a breaking change for every stack that reads it. Treat it like changing a function signature, and check every caller before you rename anything.

Here is the module's main file. It was validated with Terraform 1.10.4 against the real Nebius provider schema, as described in the source lab, which this chapter does not include.

Read the module code as its public face. The reviewer will see these blocks first, and every later section of this chapter points back to one of them.

```hcl
# code/part20/c24_module/main.tf
locals {
  public_endpoint = length(var.public_endpoint_cidrs) > 0 ? {
    public_endpoint = { allowed_cidrs = var.public_endpoint_cidrs }
  } : null
}

resource "nebius_mk8s_v1_cluster" "this" {
  name      = var.name
  parent_id = var.parent_id

  control_plane = {
    subnet_id         = var.subnet_id
    version           = var.k8s_version
    etcd_cluster_size = var.etcd_cluster_size
    endpoints         = local.public_endpoint
  }

  # The cluster holds the control plane and every node group under it.
  # prevent_destroy turns an accidental replacement into a plan-time error.
  # Removing this resource block from the code still destroys it, so review that too.
  lifecycle {
    prevent_destroy = true
  }
}

resource "nebius_mk8s_v1_node_group" "pool" {
  for_each = var.node_pools

  parent_id = nebius_mk8s_v1_cluster.this.id
  name      = "${var.name}-${each.key}"
  version   = var.k8s_version

  fixed_node_count = each.value.fixed_node_count

  autoscaling = each.value.min_node_count == null ? null : {
    min_node_count = each.value.min_node_count
    max_node_count = each.value.max_node_count
  }

  template = {
    resources = {
      platform = each.value.platform
      preset   = each.value.preset
    }
    metadata = {
      labels = each.value.labels
    }
    taints = each.value.taints
  }

  strategy = {
    drain_timeout   = each.value.drain_timeout
    max_unavailable = { count = each.value.max_unavailable_count }
    max_surge       = { count = each.value.max_surge_count }
  }

  lifecycle {
    # The pool is rebuilt node by node by the strategy above. Terraform must
    # never destroy the group object as a side effect of a typo.
    prevent_destroy = true
  }
}
```

Read the module from the top down, the way a reviewer would. The locals block builds the optional endpoint setting once. The cluster resource holds the control plane. The node group resource uses for_each to create one object per pool. The two prevent_destroy lines are the safety rails that the rest of the chapter depends on.

Three details matter. The pools use `for_each` over a map, so each pool has a stable address like `pool["gpu"]`. The address is the handle Terraform uses to track the object, and a stable handle means a stable history. Both resources carry `prevent_destroy`. And the Nebius provider uses nested attributes, so you write `template = { ... }` with an equals sign. The provider documentation page for the node group shows block syntax with no equals sign. Validating the block style against provider 0.6.82 fails with "Unsupported block type". Trust `terraform validate` over a docs example, because the validator reads the schema the provider actually ships.

Versioning is the third half. If staging and production point at the same module folder, a change lands in both on the next apply, and nobody gets a chance to see it in staging first. The fix is two repositories. A modules repository holds blueprints. A live repository holds the houses built from them. You tag modules with versions like v2.1.0 and reference them as `source = "github.com/<org>/<repo>//path?ref=v2.1.0"`. Staging runs the new tag first. The double slash in that URL is required, because it separates the repository from the path inside it.

Decide: expose pools as data, keep the module small, and pin every module and provider version.

#### 2. Remote state, locking and why the state is the crown jewel

Picture two engineers who both run apply on the same cluster within one minute. Without locking, both read the same state, both write back, and one write wins. The other write is lost without an error. Terraform Up and Running, chapter 3, lists exactly three problems with shared state: manual error, no locking, and secrets in plain text. A remote backend solves all three.

The state file is a JSON map from resource addresses in your code to real object IDs. Think of it as Terraform's notebook of what it built. The format is a private API of Terraform, which means the tool owns it and may change it between versions. Never edit it by hand. If you must change it, use `import` or the `terraform state` commands, which keep the notebook consistent.

Locking works like this. Before any operation that could write state, Terraform takes a lock in the backend. If someone else holds it, you wait or fail. The flag `-lock-timeout` tells Terraform to retry for a period, for example `-lock-timeout=10m`. The Terraform docs add that locking is automatic and silent, and that `force-unlock` exists for the case when automatic unlocking failed. The docs warn "Be very careful with this command", because unlocking while another run is live gives you two writers. A lock is a promise that one run is writing, and force-unlock breaks that promise.

Which backend locks, and how, varies. The S3 backend page says locking is opt-in through `use_lockfile`, which defaults to false, and that DynamoDB locking is deprecated. The same page says it highly recommends bucket versioning, so state can be recovered after accidental deletion. It also calls support for S3-compatible stores best effort, tested only against Amazon S3. Best effort means the vendor will try, but it does not promise the behaviour.

In practice, this means two checks before anyone trusts a backend. Confirm that locking is switched on in the backend block itself. Confirm that bucket versioning is on in the bucket, because the lock protects the write and only versioning protects the earlier copies.

That last point matters for Nebius. Its documentation page on storing Terraform state in an Object Storage bucket uses the `s3` backend with a Nebius endpoint, sets `use_lockfile = true`, and skips the AWS-specific checks. The page also notes that Terraform recommends bucket versioning, and that keeping many object versions adds cost. The solutions library says every state lives in a bucket created once by a bootstrap script outside Terraform, that generated credentials end up in state, and that the bucket must stay private. A bootstrap script is the one-time setup script that runs before any Terraform. The S3 compatibility is the vendor's claim here, and HashiCorp says it tests the backend only against Amazon S3. The bootstrap-outside-Terraform pattern is the important idea. A common alternative is to create the S3 bucket with Terraform first and then migrate state in, with `prevent_destroy` on the bucket. Either way, the state store must exist before the first stack and must outlive every stack.

Locks protect the state file. They do not protect the code. Picture two engineers, Anna and Bill, on different branches. Bill's plan would quietly undo Anna's change, and no lock stops that, because the conflict is in code and not in the state file. The rule that follows is the Golden Rule of Terraform: the main branch of the live repository is a one-to-one picture of what is deployed. Apply shared environments only from main, so the code you review is the code that runs.

Decide: use a versioned, private, locking remote backend created outside the stacks it serves, and apply only from main.

#### 3. State splitting and blast radius

Imagine one state that holds the network, the cluster, three GPU pools, the buckets and the Helm releases. Helm is the package manager that installs software onto Kubernetes. A typo in the Helm values makes plan slow, makes review impossible, and puts the cluster itself in the blast zone. The blast radius is how much breaks when one change goes wrong. A ship's bulkheads are the picture to keep in mind: separate compartments stop one hole from sinking everything. One big state costs you slow plans, wide permissions, big mistakes and unreviewable diffs, and each of those gets worse as the state grows.

Two questions decide the split. How often does this piece change? What does it cost when it fails? A piece that changes often and costs little can live in a small, fast state. A piece that changes rarely and costs a lot belongs in a state that few people can touch.

There are two ways to isolate state, and one is recommended. Workspaces keep several states in the same backend with the same credentials. That makes them unsuitable for separating staging from production, because nothing in the code or the shell shows which workspace you are in. File layout is the recommended way: a folder per environment, a folder per component inside it, and a different backend and credentials for each. The folder path then tells the reviewer which state a change touches.

Component boundaries should follow rate of change and cost of failure. The network changes a few times a year. A node pool changes with capacity. Helm releases change daily. Keep slow, dangerous things in their own state, and let fast things live in a state where a mistake is cheap. The question to ask about each piece is simple: how often does it change, and what breaks if it goes wrong?

A useful test for any split is to ask who would notice if the piece broke. If only the platform team notices, the piece belongs with the platform team's state. If every service notices, the piece needs the strictest guards.

The nebius-solutions-library `k8s-inference` README is a real example. It has two Terraform stages. The `cloud` stage holds one state for clusters, pools, filesystems, static IPs, identities, registry, buckets and the managed database. The `platform` stage holds one state per cluster for Helm releases, manifests, tenants and API keys. The tfvars file has a `protect_data` setting at the top level. The README also describes one cluster per GPU region plus a CPU control cluster. That layout is the library's choice, not a Nebius standard, so quote it as an example and not as a rule.

Read the diagram as a dependency chain. The state bucket sits underneath everything, because every stack reads and writes its state there. The arrows labelled with the cluster ID show where the cluster's identity travels to the platform stages.

Stacks talk through outputs. One stack publishes `cluster_id`, and the next reads it through a remote state data source or through variables fed by CI. The first is the `terraform_remote_state` data source. A reader of remote state needs read access to the other state, which may include secrets, so many teams prefer passing IDs as variables. Passing IDs keeps the reader's permissions narrow.

The *Production Kubernetes* chapter on deployment models adds the cluster-level view. Smaller clusters mean a smaller blast radius, and it says to federate regionally and then globally. It also treats clusters as replaceable herd animals, which means a cluster is one of many and is not treated as a pet. That idea carries over directly to Terraform. If a cluster is cheap to rebuild from code, a bad cluster is a rebuild, not an emergency.

The point of this section is the same as the point of the part. A cluster that can be rebuilt from code is a smaller risk than one that can only be repaired by hand. Keep that in mind when you decide how much to put into each cluster's state.

Decide: one state per environment per component, and split on how often it changes and how much it hurts when it breaks.

#### 4. Safe changes: read the plan, guard the stateful things, keep history

The plan is where you catch disasters, if you read it. Picture a reviewer who scrolls past a thousand lines of plan and approves the change at the bottom. The Terraform book in the source warns that a plan of thousands of lines hides the one line that deletes the database. So keep plans small, and add a machine check for the lines that matter. A later section builds one.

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

#### 5. Node pool design for GPUs: capacity, zones, drivers and upgrades

You are asked to size the GPU pool in a new cluster, and the Terraform part looks easy. The hard part is that a GPU node is scarce, slow to get and expensive to lose. Resilience design starts from that fact, so the five questions below come before you write the first resource.

First, quota. Nebius documents quotas per project and per region, with different limits possible per project. Only users in groups with the admin role can change them, and a quota can be lowered automatically if usage stays well below the limit for a long time. You get an email and usually two days of grace before that happens. The provider also has a `nebius_quotas_v1_quota_allowance` resource. It exists in the provider schema. Managing quotas with it was not tested. A pool that plans fine can still fail to apply because quota or capacity is short. A valid plan is not a promise of GPUs.

Second, capacity type. The solutions library describes three kinds of pool: spot with a price cap, on demand, and reserved. For reserved pools it says capacity blocks are used first, and that reserved pools roll with zero surge, because a full reservation cannot surge. This is a real constraint on your upgrade strategy. If you cannot surge, then `max_unavailable` must be at least one. That matches the validation rule in the module, which rejects both being zero. The provider docs say the same: both cannot be 0.

Third, fixed size or autoscaling. The provider doc says `fixed_node_count` and `autoscaling` cannot be combined, and that a group with NVLink cannot change `fixed_node_count` at any time. NVLink is the high-speed link between GPUs inside one machine. The library says InfiniBand pools need 8-GPU presets and that the autoscaler never adds InfiniBand nodes. InfiniBand is a high-speed network for linking machines. So training-style pools are fixed. Over Ethernet, the library says an endpoint pool can scale from zero on its own. My design rule, which is reasoning and not a Nebius rule, is to run GPU serving pools fixed at N plus one and let a separate scaling layer act on workloads above them.

Fourth, zones and regions. The provider documentation and schema show no zone argument on the node group. The cluster takes a subnet. Nebius has not published its zone model, so this part does not claim one. What the library does publish is the multi-region pattern. Each region is its own block with a project, a subnet, a weights filesystem and its pools. A model asks for a GPU class and the cheapest free pool serves it. To add a region, you add a block and apply. The design principle is the same on any cloud: spread the failure domain across independent stacks, not within one state.

Zones are a good example of a question the code cannot answer for you. Ask the provider and the platform team what the failure domains really are before you promise anyone that a zone loss is survivable.

Fifth, the driver stack. Nodes need NVIDIA drivers and a device plugin. The node group `gpu_settings` has `drivers_preset`, and the provider docs say to leave it empty for GPU nodes without preinstalled drivers, including DRA-enabled groups. DRA is dynamic resource allocation, a newer way to hand special devices to pods. The `k8s-training` directory in the library prepares clusters with the GPU Operator and Network Operator. An operator is a controller that installs and manages a set of cluster parts. The point for Terraform design: the driver and operator layer belongs in the `platform` stage, not the pool resource, so a driver upgrade is a Helm change with a small blast radius. Which drivers a given preset ships with is something to check against the current docs.

Sixth, upgrades. A node image or version change is where pools die. The provider doc says most template changes roll out new nodes, while changes to taints and labels apply only to nodes created afterwards. So a taint change looks harmless in the plan and does nothing to existing nodes. It also says the defaults for `drain_timeout`, `max_surge` and `max_unavailable` are changing, and tells you to check `status.strategy` for the real values. Do not rely on defaults. Set the strategy explicitly, as the module does. Production Kubernetes, chapter 2, names three upgrade strategies: cluster replacement, node replacement and in-place upgrade. It orders them from highest cost and lowest risk to lowest cost and highest risk. It suggests using one strategy everywhere so production repeats what staging proved.

Also keep the cluster's control plane highly available. The provider docs say `etcd_cluster_size` defaults to 3, described as highly available. The module refuses any other value. Production Kubernetes, chapter 2, also warns against etcd spread across regions. The control plane is the part that keeps the cluster's state, so losing it costs more than losing a pool.

| Concern | What the sources say | Design response |
| --- | --- | --- |
| Quota | Per project and per region, admin-only change | Check quota in the pipeline before apply |
| Capacity type | Spot, on-demand, reserved with zero surge | Set `max_unavailable` at 1 or more |
| Size | Fixed or autoscaling, never both | GPU serving pools fixed at N plus 1 |
| Taints and labels | Apply to new nodes only | Plan shows a change that does not roll nodes |
| Defaults | Strategy defaults are changing | Always set the strategy |
| Drivers | Preinstalled or via operator | Operators in the platform stage |

Use this table as a checklist when you write the pool block. Each row names a concern, what the sources say about it, and the one design response that the module takes. A reviewer who asks about any row should get the answer from the code.

Decide: write the upgrade strategy and capacity assumptions into the module inputs, so a reviewer can see them.

#### 6. Drift, and why the plan is a health check

Drift is the gap between code and reality. Picture someone scaling a pool from the console during an incident, which is a sensible move in the middle of the night and a problem for Terraform the next morning. Terraform now disagrees with the world, and the next apply would try to undo the console change. A simple health check: run plan in a few random live folders. If the answer is always no changes, your code matches reality. A small diff now and then means someone edited by hand. A huge diff means the code is useless.

Drift is easy to ignore, because nothing breaks on the day it starts. The cost shows up later, when a routine apply quietly reverts a change that someone made for a reason. That is the moment the drift check earns its place.

Two flags turn drift into a signal you can alert on. The Terraform plan docs describe `-refresh-only`, which updates state to match the outside world without proposing changes to resources. They also describe `-detailed-exitcode`: zero for no changes, one for error, two for changes present. Together they give you a scheduled drift job. The job runs plan with a detailed exit code, and exit code 2 opens a ticket with the diff. The mechanism was exercised on a local file resource, not on Nebius. A refresh-only plan with no outside change exits 0. After the file is edited by hand, the same command exits 2 and printed a note that objects had changed outside Terraform. The plan changes nothing, and an ordinary plan also exits 2 and wants to recreate the file. Running `apply -refresh-only` then only rewrites the state. Treat that as a demonstration of exit codes, not a drift job against a GPU cluster.

A drift job is the scheduled version of the health check above. Each run answers one question: has the world moved away from the code? The exit code is the answer, so the job can open a ticket without a human reading the whole plan.

Decide, per drift item, whether the code or the world is right. Fix the code if the emergency change was right. Re-apply if it was wrong. Never leave it.

#### 7. Secrets in a world where state is plain text

The first two rules of secrets are the same sentence twice: do not store secrets in plain text. A secret you pass to a resource ends up in the state file, and the state file is plain text unless the provider protects it. Remote backends reduce the risk by encrypting at rest and by controlling access, but they do not remove the secret from the file. Encryption at rest means the file is scrambled on the disk of the storage service.

The fact that makes secrets hard is simple. Terraform has to know the value to manage the resource, and whatever it knows, it may write down. The rest of this section is about limiting where that written copy can go.

The Nebius provider has its own answer. Its sensitive values page, which requires Terraform 1.11 or later, describes write-only arguments in a `sensitive` object, ephemeral variables declared with `ephemeral = true`, and ephemeral resources. Values passed this way are not written to state. Write-only means the value goes to the provider and never comes back into the state file, so the state has nothing to leak. The cost is that Terraform cannot detect changes in write-only arguments, so you bump `sensitive.version` to trigger an update. The page tells you to run plan first, because some changes can replace the resource.

The solutions library says generated credentials end up in the state and the bucket must stay private. That is the honest trade-off of the older pattern. The state is convenient, because Terraform can read the credential back on the next run, and the same convenience makes the state a target. Keep that trade in view when you explain why the bucket is treated as the most sensitive store.

The honest message for an interview is the trade-off, not a claim that the older pattern is safe. Say what the state holds, who can read it, and what you would change if the team had the choice.

Decide: prefer write-only or ephemeral secrets, and protect the state bucket as if it held every password.

#### 8. Testing a module before it touches a cluster

Picture a reviewer asking the question that every module eventually faces: how did you test this? Infrastructure code without tests is broken, and "How did you test this?" is the most important code review question. Tests split into static analysis, plan tests, and real apply-and-destroy tests. Use several, because each catches different bugs. Run real tests in an isolated sandbox account and clean up regularly to control cost.

Testing a module is a conversation with the next engineer who will change it. Each test states a rule in code, so the rule survives after the author has left the team.

For GPU modules, a full apply test costs GPUs, so most tests should be cheap. Think of the test layers as a pyramid. The base is fast and free, and the top is slow and expensive. Here are four layers, cheapest first.

The first layer is `terraform fmt -check` and `terraform validate`. Validate checks syntax and schema offline once the provider is installed, so it can run on every commit without touching a cloud account. The second is `terraform test`, built in since Terraform 1.6. The docs say `command = plan` makes a test behave like a unit test and `apply` like an integration test. Provider mocking arrived in 1.7. A mock provider is a fake provider that returns made-up results. The module's tests use a mock provider and `expect_failures` to prove the validation rules reject bad input. A test that expects a failure is how you prove a guard works.

The cheap layers catch the typos and the broken references that waste the most time. The expensive layer catches the problems that only a real provider can show, such as quota and capacity. Each layer covers a gap the others leave.

```hcl
# code/part20/c24_module/tests/c24_pools.tftest.hcl
# Plan-only tests with a mocked provider: no credentials, nothing is created.
mock_provider "nebius" {}

variables {
  name        = "demo"
  parent_id   = "project-e00demo"
  subnet_id   = "vpcsubnet-e00demo"
  k8s_version = "1.31"
  node_pools = {
    gpu = {
      platform         = "gpu-h100-sxm"
      preset           = "8gpu-128vcpu-1600gb"
      fixed_node_count = 4
    }
  }
}

run "valid_fixed_pool" {
  command = plan

  assert {
    condition     = output.pool_summary["gpu"].mode == "fixed"
    error_message = "A pool with fixed_node_count must report mode fixed."
  }
}

run "rejects_fixed_and_autoscaling_together" {
  command = plan

  variables {
    node_pools = {
      gpu = {
        platform         = "gpu-h100-sxm"
        preset           = "8gpu-128vcpu-1600gb"
        fixed_node_count = 4
        min_node_count   = 1
        max_node_count   = 4
      }
    }
  }

  expect_failures = [var.node_pools]
}

run "rejects_stuck_upgrade_strategy" {
  command = plan

  variables {
    node_pools = {
      gpu = {
        platform              = "gpu-h100-sxm"
        preset                = "8gpu-128vcpu-1600gb"
        fixed_node_count      = 4
        max_unavailable_count = 0
        max_surge_count       = 0
      }
    }
  }

  expect_failures = [var.node_pools]
}

run "rejects_floating_version" {
  command = plan

  variables {
    k8s_version = "latest"
  }

  expect_failures = [var.k8s_version]
}
```

Read the tests as a list of promises. Each run block names one rule, sets the inputs for that rule, and either asserts a result or expects a failure. The expect_failures lines prove that a bad input is rejected, and that is the part a reviewer should check first.

The third layer is policy on the plan. The usual way is to convert the plan to JSON with `terraform show -json` and hand it to Open Policy Agent, a general policy engine. The source lab uses a small Python script instead, so you can run it anywhere without installing another tool. The fourth layer is a real apply in a sandbox project with a tiny pool, run on a schedule and not on every commit, because it is the only layer that can see quota and capacity.

Decide: put the cheap layers on every pull request, and the expensive one on a schedule.

#### 9. CI/CD for infrastructure

Think about who may run apply. Picture a new engineer asking whether they can run apply from their laptop against production. CI/CD means continuous integration and continuous delivery, the automated pipeline that tests and applies changes. A deployment server is the recommended place to run apply. The reasons are fully automated runs, a consistent environment, and better permissions management. The aim is that people hold no standing production credentials and the pipeline does. This is inference from the permissions argument, not stated by the source.

A pipeline makes the rules visible. When the deploy path is written in the repository, every person can see who may approve what, and a change to that path is itself reviewed.

A sound pipeline has three stages. On a pull request: format, validate, test, then plan, and post the plan and the risk check result as a comment. On review: a human reads it. Destroys and replacements need a named approver. On merge to main: apply the saved plan from the PR, not a fresh one. If main moved in the meantime, plan again. The pipeline also runs the scheduled drift check from the drift idea above, so drift is caught between changes and not during the next one.

The risk gate is where your resilience design lives. A plan that creates is fine. A plan that updates a pool is a normal review. A plan that deletes or replaces a cluster or node group is blocked until a person writes the address into an allow list. The allow list is a written record of who accepted the risk and which address they accepted. The script in the source lab implements exactly that.

A block on destroys is not a block on change. Most updates still flow through review without friction. The gate is aimed only at the actions that cannot be undone quickly.

Lock behaviour needs a policy too. CI jobs use `-lock-timeout` so they queue behind each other. They never use `-lock=false`, which the docs do not recommend. Force-unlock is a human action with a ticket, so the record shows who broke the lock and why.

Decide: humans propose, the pipeline applies, and destroys require a named human approval.

#### 10. Disaster recovery of the state itself

Now the nightmare. The state file for the production cluster is gone, or it is corrupt. Nothing in the cloud has changed. The cluster is still running, serving users, and Terraform just does not know it. Every plan now looks like a plan to create everything, which is the most dangerous plan you can read.

Prevention comes first. Versioning on the bucket is the key. The docs recommend it for recovery from accidental deletion and human error. With versioning you restore the previous object version. After restoring, plan should show only the changes made since that version. Read it carefully before apply. A restored state can be a few operations behind reality, so the plan shows you the gap.

Versioning costs storage, and the Nebius page says so. The trade is worth making for the state bucket, because the cost of losing the state is far larger than the cost of keeping old copies.

If the state is truly lost, you rebuild it. For each object you write the `import` block, or use `-generate-config-out` for a draft of the resource, and run plan until it shows no changes. The manual import workflow works best when you can easily get the IDs from your cloud. Under the Golden Rule, a plan which fails entirely or shows a gigantic diff means your code has no relation to reality. If you have that at the end, you have not finished.

Design for this before it happens. Keep state small and split, so a loss hits one component. Keep the bucket in a different project or account from the stacks, so one deletion cannot take out both. Test the restore on a schedule, in a scratch project. Document the lock procedure. Alert on the state bucket itself: deletes, policy changes and access from unexpected identities.

Decide: a backup you have never restored is a hope, so rehearse the state restore on a calendar.

### How to answer out loud

The panel asks you to design the code before they ask about the failure. Answer in order, and say each layer out loud so the interviewer can follow your structure.

#### Question 1. "Design the Terraform for a new GPU cluster."

Say the order. First, the layout: state bucket outside the stacks, then network, then cluster and pools, then platform software, each its own state. Second, the module API: pinned versions, pools as a map, validation that rejects unsafe values. Third, the safety layer: `prevent_destroy` on cluster and pools, a plan check for deletes. Fourth, the pipeline: plan on PR, human approval for destroys, apply from main. Expect the follow-up "why not workspaces", and answer with the reason: same credentials and no visibility into which workspace is active.

#### Question 2. "`terraform apply` deleted a production node pool. What now?"

Stop further applies first. Pause the pipeline and hold the lock. Then assess impact, not cause: which workloads lost nodes, what is pending, and which other pools or regions can take traffic. Restore service before you chase the cause. Then restore the pool by reverting the code and applying, but state the GPU capacity risk: new nodes may not be available quickly, so shift load meanwhile. Finally the cause and prevention. The interviewer will expect the impact step before the cause step, and that order is the point of the answer. See Scenario B below for the full path.

#### Question 3. "How do you stop two people changing the same cluster?"

There are two layers. Locking in the backend serialises state writes, with `-lock-timeout` for waiting. Branch discipline serialises the code: shared environments are applied only from main, because locks cannot catch Anna and Bill. Mention that `force-unlock` is for dead locks only, and that a live run must never be broken by someone who only wants to move faster.

#### Question 4. "How do you upgrade Kubernetes on a GPU pool without downtime?"

Say you set the strategy explicitly. Surge if capacity allows, or one unavailable at a time if not. Drain timeout long enough for in-flight requests to finish. Canary on a staging pool first, one strategy everywhere. Name the limit: reserved capacity cannot surge. Do not claim a Nebius default, since the docs say the defaults are changing, and say that you would read the live values first.

#### Question 5. "The state is lost. What do you do?"

Check bucket versions first, restore, and read the plan. If nothing is left, import each object and iterate until plan shows no changes. Then explain prevention: versioning, a separate project for the bucket, restore drills. Keep the order clear, because a candidate who starts importing before checking versions has skipped the cheapest recovery.

#### Question 6. "How do you test a module?"

Walk up the pyramid: format and validate, `terraform test` with a mock provider, policy on the plan JSON, a scheduled apply in a sandbox. Say what each layer catches and what it misses. Plan tests cannot catch quota or capacity failures. Only real apply can, so say that the sandbox apply is the layer that covers the gap.

### Terraform in an interview

This short section lists the questions that interviewers ask about Terraform, in the form they are usually asked. Try to answer each one in your own words before you check the points below it. The Terraform reference material in the source is a longer study guide, so this section keeps only the questions and the short answers you will need in the room.

- What is Terraform state, why is it needed, and what can go wrong with it? State maps your code to real objects. It can be lost, corrupted, stale, or exposed, so it needs a private, versioned, locked backend.
- Explain plan and apply. What does `-out` give you? Plan shows the changes. Apply runs them. `-out` saves the exact plan, so apply runs the reviewed plan and not a fresh one.
- How does Terraform decide the order of work? It builds a dependency graph from references between resources. `depends_on` adds an order that no reference shows.
- A plan shows a replace on a database. What do you do? Stop. Find out why it wants to replace. Check which argument forces it. Prefer a change that does not replace. Protect the object with a lifecycle rule if it must not be replaced.
- How do you bring existing infrastructure under Terraform? Use import, then read the plan until it shows no changes.
- How do you rename or move resources without recreating them? Use a moved block.
- Workspaces or directories for environments? Directories, with a separate backend and credentials for each environment.
- How do you handle drift? Detect it with a scheduled plan using the detailed exit code. Decide whether the code or the world is right, then fix one of them.
- Local state or remote state? A remote backend gives shared storage, locking and encryption. Local state has none of those.
- Two engineers apply at the same time. What stops corruption? The state lock stops two writers. Applying only from main stops two different versions of the code from fighting.
- How do you handle a secret that Terraform must create? Prefer write-only or ephemeral values. Keep the state private if the value must be stored.
- Count or for_each? for_each keys each object by a name. Removing an item from the middle of a count list shifts the addresses of the items after it. That shift can cause a replace.
- What does create_before_destroy do, and what can break? It builds the new object before removing the old one. It needs both objects to coexist, and it can spread to dependencies.
- How do you stop someone destroying a checkpoint bucket? Use prevent_destroy, deletion protection, narrow IAM and a policy check on the plan.

### Worked scenarios

#### Scenario A. A plan says one destroy

A pull request renames the pool key from `gpu` to `h100` in the live repository. The CI job posts the plan. You must decide if it merges, and the plan is the only evidence you have.

Reason it through. Renaming a map key changes the resource address. Terraform sees `pool["gpu"]` as removed and `pool["h100"]` as new. That is a delete plus a create, unless a `moved` block links them. The risk script catches the delete, which is exactly the job it was written for.

The lesson is that a key is an address, and an address is a promise to Terraform about identity. Change the key, and you have changed the promise.

Removing a key from the map produces the same plan as renaming it, so the fixture is a real plan JSON. It came from the real Nebius provider with a dummy token, a hand-written state, and the guard removed so the plan could finish. The guard is the check that normally blocks a destroy at plan time, so removing it lets the plan finish and show you what it wants to do. Running the checker on it:

The command is short, but it does the most important job in the chapter. It runs the risk checker against a real plan captured from the provider, and it shows you what a pipeline would see. The checker script is in the source lab, which this chapter does not include.

```bash
python3 code/part20/c24_plan_risk.py code/part20/c24_fixtures/c24_plan_delete_nodegroup.json
```

Output, run on the source author's Mac:

```text
CRITICAL nebius_mk8s_v1_node_group.pool["gpu"]: plan destroys stateful nebius_mk8s_v1_node_group (delete_because_each_key)
```

The output is deliberately short. A CRITICAL line with an action reason is what a reviewer needs to see in the pull request comment. The reviewer does not need the whole plan to make the decision, only the line that changes the answer.

The exit code is 1, so the pipeline stops. The action reason in the JSON, `delete_because_each_key`, says the instance key is no longer in the `for_each` map, which tells the reviewer the cause at a glance. The fix is a `moved` block from `pool["gpu"]` to `pool["h100"]`, plus a re-plan that must show no delete. Or keep the key and put a human-readable name in the pool's name field, so the address never changes.

Answer: do not merge. Add the moved block, and require the plan to show zero destroys before anyone approves the change.

#### Scenario B. Apply deleted a production node pool

It is 14:05. A pipeline run finished green. At 14:07 the inference alert fires: capacity has dropped by a third and requests are queueing. You find the node pool is gone. A green run and a missing pool are two facts that cannot both be the whole story, so start by checking what the run actually did.

The first minutes of an incident like this are about the signal, not the cause. The alert says capacity is gone, so the first job is to find out what capacity is still there.

Step one is to contain. Pause the pipeline so no other run changes things. Check the lock state. Tell the incident channel what you know and what you do not. This is the same method as in the incident topic: protect users first.

Step two is impact. List which services ran on the pool. Check the other pools and regions for spare capacity. Shed load or fail over at the router, as the routing and load-shedding topics describe. Do not touch Terraform yet, because a rushed apply during an incident is how the second outage starts.

Step three is restoring the pool. The state no longer holds the pool, so a re-apply of the previous commit creates a new one. Do not import the old ID, because the object is gone. Before you apply, run the plan and read it. Then check quota and capacity, since GPU nodes are scarce. Expect that nodes take time to appear, and that local disk data on the deleted nodes is lost.

One path needs caution. If the delete was only a state change, for example someone ran `terraform state rm`, then the real pool still exists. Check with the provider CLI before you apply anything, because applying would try to create a duplicate or fail on a name conflict. The fastest fix can be to put the object back into state with an import.

Step four is the cause. The usual suspects: a renamed key without a moved block, a removed resource block, the wrong variable file for the wrong environment, a module version bump that changed addresses, or a plan nobody read. Step five is prevention, in this order: `prevent_destroy` on pools, the plan risk gate in CI, one state per cluster, a named approver for destroys, and apply from the saved plan. The order puts the cheapest and most automatic guard first.

Answer in the interview with that order. Say plainly that restore speed depends on GPU capacity, which Terraform cannot create out of thin air. The interviewer is listening for whether you separate what the code can fix from what only the provider can supply.

#### Scenario C. The state bucket is deleted

Your state bucket was deleted by a cleanup script. Versioning was off. You have the code and a running cluster, and the cleanup script's author is in the meeting, looking worried. Your job is to rebuild the map without touching the territory.

Reason it through. Versioning would have saved you, and the docs highly recommend it, so state that mistake first. Now you rebuild. Start with the smallest stack, the network. Write an `import` block per object with the real ID from the Nebius CLI or console. Run plan. A diff means your code and the real object differ, so fix the code, not the cloud. Move up to the cluster, then the pools. Do not apply anything that plans a replace or delete, and treat a gigantic diff as a stop sign. After you finish, enable versioning, move the bucket to a protected project, and add the restore drill.

A useful habit during a rebuild is to write each import with a comment that names the source of the ID. When the next engineer reads the file, they can see where each identity came from, and they can check it against the cloud console.

Answer: import in dependency order and demand a clean plan at each step. Dependency order means the network before the cluster, and the cluster before its pools, so each import has a parent to attach to.

### Drill questions

Each question below checks one idea from the chapter. Answer it in a few sentences, and name the object or the command you would look at first.

<details><summary>1. Why does a pool map key matter for resilience?</summary>

The key is part of the resource address, such as `pool["gpu"]`. Renaming it makes Terraform plan a delete and a create. For GPU pools that can mean losing scarce nodes. A moved block keeps the object.

</details>

<details><summary>2. What does prevent_destroy not protect you from?</summary>

The docs say it does not stop destruction if you delete the resource block from the code. It also blocks `terraform destroy` and can make some changes impossible. So pair it with a plan check.

</details>

<details><summary>3. Why are workspaces a poor way to separate staging from production?</summary>

There are two reasons. All workspaces share one backend and one set of credentials. And nothing in the code shows which workspace is active, so it is easy to run destroy in the wrong one. Use separate folders with separate backends.

</details>

<details><summary>4. What does a state lock protect, and what does it not?</summary>

It serialises writes to the state file so two runs cannot corrupt it. It does not protect against two branches with different code applying in turn. For that you apply shared environments only from main.

</details>

<details><summary>5. A teammate asks to use force-unlock because a run seems stuck. What do you say?</summary>

First check that no run is live, because unlocking under a live run gives two writers. The docs say to be very careful. Use the lock ID Terraform prints and write down why it was needed.

</details>

<details><summary>6. What does -detailed-exitcode return, and how do you use it for drift?</summary>

Zero for no changes, one for an error, two for changes present. Run plan on a schedule with that flag. Exit code two opens a ticket with the diff.

</details>

<details><summary>7. How do you roll a node pool upgrade without downtime on Nebius?</summary>

Set the node group strategy yourself: `max_surge`, `max_unavailable` and `drain_timeout`. The docs say both surge and unavailable cannot be zero, and the defaults are changing. Reserved capacity cannot surge, so allow one unavailable.

</details>

<details><summary>8. Why might a taint change in a plan not fix existing nodes?</summary>

The provider docs say changes to taints and metadata labels apply only to nodes created afterwards and do not trigger a rollout. Existing nodes keep the old taints until they are replaced.

</details>

<details><summary>9. Where do secrets go, and why is state a problem?</summary>

Secrets passed to resources are stored in state in plain text. Use write-only or ephemeral values where the provider supports them, keep the bucket private and encrypted, and give CI a narrow identity.

</details>

<details><summary>10. How do you test a Terraform module cheaply?</summary>

Run format and validate, then `terraform test` with `command = plan` and a mock provider, then policy checks on the plan JSON. Run a real apply in a sandbox only on a schedule. Plan tests cannot see quota or capacity failures.

</details>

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

### Basics before you start

In simple words, Prometheus is a system that collects numbers from your services at a fixed interval and stores them as time series. A time series is one number tracked over time, with a timestamp for each value. PromQL is the query language that reads those numbers. Grafana is a dashboard tool that draws the query results as panels. A trace is the record of one request as it moves through several services.

Some terms come up again and again in this part.

- Metric. A named number, such as `gateway_requests_total`.
- Label. A key and value tag on a metric, such as `model="m1"`. Each label value creates its own series.
- Series. One metric with one set of label values.
- Scrape. One visit by Prometheus to a service to read its current numbers. The scrape interval is the time between visits, often 30 seconds.
- Counter. A number that only goes up, and goes back to zero when the process restarts.
- Gauge. A number that rises and falls, such as a queue length.
- Histogram. A set of counters that count how many requests finished at or under each size limit, called a bucket.
- le label. The label on a histogram bucket that says the upper limit, short for less than or equal to.
- Range vector. A set of samples over a time window, written with square brackets, such as `[5m]`.
- Instant vector. One value per series at one moment.
- Quantile. A value under which a stated share of requests fall. The 0.99 quantile, also called p99, is the value that 99 percent of requests beat.
- Alert rule. A query plus a condition that sends an alert when the condition holds.
- Alertmanager. The component that receives alerts and groups, routes, silences and inhibits them before a person is paged.
- Recording rule. A query that Prometheus runs on a schedule and saves as a new series.
- Span and trace. A span is one timed piece of work. A trace is a set of spans for one request.
- Exemplar. A sample attached to a metric that holds a trace ID, so a graph point can link to one trace.

A tiny example: `rate(gateway_requests_total[5m])` reads five minutes of samples and gives the per-second rate of requests. Each word in that query has a job, and the rest of this part explains the traps around each one.

### What the interviewer is testing

The interviewer shares a screen. A dashboard shows a flat, healthy p99 while the customer channel is full of complaints. They ask: "Here is the query behind this panel. What is wrong with it?" You have about two minutes to find the bug, say why, and write the fix.

Notice the mismatch first. The picture on the screen is calm and the people writing in the channel are not. That gap is the whole reason the interviewer picked this panel. Either the query is hiding something, or the data is, and your job is to work out which one before you say anything about the fix.

The job posting asks for deep experience with Prometheus and Grafana. Nebius has not published how its own monitoring is built. So the interviewer cannot test your memory of internals. They test whether you know how the query language fails quietly, because a query that fails quietly is the one that wakes nobody up.

This part serves two rounds. In the Linux and incident rounds you read dashboards under pressure. In the system design round you justify how you would alert and trace a streaming request. SLO maths and burn-rate alerts are covered in the observability material, and pipeline architecture is covered in the pipeline topic. This part owns the query, the alert rule, the dashboard and the trace.

A realistic question: "Your p99 TTFT panel uses `avg` across pods and the alert flaps every night. Walk me through what is wrong and how you would prove it." TTFT means time to first token, the delay before a model starts its answer.

### The core ideas

Picture a dashboard review where every panel on the wall hides one trap in its query. The ideas below are the traps, in the order you are likely to meet them while you read a screen out loud.

#### 1. Counters, resets and what rate really computes

Picture a deploy that goes out in the middle of the afternoon. The gateway pods restart, and the request counter on each one falls back to zero. A dashboard that subtracts this morning's counter from this evening's counter now shows a negative number of requests, and no user caused that.

A counter only goes up, except when a process restarts and it falls back to zero. Dashboards that subtract two counter values break at that moment, because the subtraction has no idea a restart happened. The Prometheus docs say `rate` adjusts automatically for breaks in monotonicity, such as counter resets after target restarts. Monotonicity is the plain word for only going up. So the function spots the drop and repairs it, and you do not have to write that repair yourself.

The `rate` function gives the per-second average increase over the range you pass. The docs say it extrapolates to the ends of that range. Think of the range as a ruler laid over the graph. `rate` draws a straight line through the samples inside the ruler and reads its slope, then stretches that line to reach both edges of the ruler. `increase` is the same maths multiplied by the number of seconds in the window. That is why `increase` over ten minutes often returns 1.11 for a counter that went up by exactly one. The stretching is a feature, and an equality check against a whole number will never match.

The exercise test in this part shows both sides. A counter that climbs by ten a minute and restarts at zero gives minus ten when you subtract it from its value ten minutes earlier. The same counter through `increase` gives 88.9, which is the real work done once the reset is repaired. Read that pair slowly. The subtraction gets the sign wrong, and the `increase` answer is the work the service really did. Nothing in the data changed between the two queries. Only the function did.

**Never subtract counters yourself. Use `rate` or `increase`, and never compare the result with a whole number.**

#### 2. rate versus irate, and the range-selector trap

Imagine you have just added a panel for the gateway, and it shows nothing at all while traffic is flowing. You write `rate(gateway_requests_total[30s])` and the panel is empty. Nothing is broken in the service. The range is too short.

A range selector is the part inside the square brackets. It covers the interval from the evaluation time back by its length, so each time the panel refreshes, the query looks only at the samples that fall inside that window. The docs say it is left-open and right-closed. In plain words, a sample sitting exactly on the old edge of the window is left out. With a scrape every 30 seconds, a 30-second range holds one sample. One sample cannot make a slope, so the result is empty.

Two samples is the bare minimum, and it is still too thin for a stable answer. Grafana has a variable built for this, `$__rate_interval`, and it is designed to capture at least four scrape samples. Its formula takes the larger of the dashboard interval plus the scrape interval, and four times the scrape interval. The docs warn about one mismatch in particular. If the data source is set to 15 seconds while the real scrape is 60 seconds, the window becomes too small and rate can return no data. Treat four scrape intervals as your floor.

`irate` is different, and it is easy to pick by accident. The docs say it uses only the last two data points. That suits a fast-moving counter on a graph, where you want to see every wiggle. In an alert it is a trap. One quiet pair of samples at the end hides a burst that happened a minute ago, so the alert sees calm when the service had a problem. The exercise test feeds a counter that jumps by 100 and then stays flat. At the end `irate` says zero. `rate` over five minutes still reports the 0.33 per second that the burst left behind, and that is the number an alert should look at.

**Pick a range of at least four scrape intervals, use `rate` in alerts, and keep `irate` for graphs of fast counters.**

#### 3. Aggregate after rate, never before

Your gateway runs as two pods behind one service, and a manager asks for the total request rate across the fleet. The quick answer feels natural. Two pods report a request counter. One restarts. You want the fleet rate. The tempting query sums the counters first and then asks for the rate of the sum.

Summing first throws away the reset. When pod A falls from 100 to 0 while pod B climbs by 100, the sum stays flat. In the sum, the drop in A and the climb in B cancel each other out, so the reset is invisible. The work pod A did before the restart is lost from the total. The docs say to take a `rate` first and then aggregate, so each pod's reset is repaired before anything is added together. In the exercise test the sum-first form reports 1.38 per second and the correct form reports 1.79.

The same order applies to ratios. The Prometheus recording-rule guide says to aggregate numerator and denominator separately and then divide. A ratio of two summed rates is correct. An average of ratios is not, because it gives every pod the same vote even when one pod served most of the traffic. The guide also says never to take the average of a ratio or an average of an average.

**Rate per series, sum by the labels you want to keep, then divide.**

#### 4. Histograms: keep le, then take the quantile once

Your p99 panel looks simple, but underneath it sits a set of counters called buckets. Think of a histogram as a row of boxes. Each box has an upper bound, and it counts every request that finished at or under that bound. The boxes are cumulative, so the box for a larger bound also holds everything the smaller boxes hold.

A latency histogram is a set of cumulative bucket counters, one per upper bound, with a label called `le`. The label stands for less than or equal to. The function `histogram_quantile` reads those buckets and interpolates inside the bucket that holds your quantile. Interpolate means estimate a value between the two bounds of that bucket. The function needs the `le` label to do that, because without it the function cannot tell one bucket from another.

Here is the trap in practice. A dashboard author wants a p99 for each model, so they write a sum that keeps the model label and drops everything else. The docs say that when you aggregate classic histograms, `le` has to be in the `by` clause. Write `sum by (le)` or `sum by (model, le)`. If you write plain `sum`, the label is gone and the function returns nothing. If you write `sum by (pod)`, you get nothing too, because `le` is dropped there as well. The exercise test confirms both return an empty result.

The next trap is averaging percentiles, and it is the one interviewers like best. A percentile of a pod says nothing about how many requests that pod served. Picture a busy pod next to a nearly idle one. In the test, pod A serves 1,000 requests per step and has a p99 of 0.95 seconds. Pod B serves ten and has a p99 of 1.99 seconds. The average of the two is 1.47. The p99 of all the requests together is 0.99 seconds. The busy pod dominates the truth, because most of the users sat on it. The average gives both pods equal weight, so a nearly idle pod drags the number up by half.

There is also a limit that no query fixes. The docs say the highest bucket must have an upper bound of `+Inf`, which means everything above the last named bound. A histogram with no observations returns `NaN`, which is the not-a-number value. So an empty histogram looks like a broken panel rather than a quiet one. The SLO topic in the observability material covers choosing bucket boundaries at your SLO limit, and that choice decides how precise the answer can be.

**Sum buckets by le across everything you want in the answer, take the quantile once, and never average quantiles.**

#### 5. Gauges, saturation and dashboards that tell the truth

A panel shows average KV cache usage at 53 percent. It looks comfortable. One of three pods sits at 100 percent and is rejecting work. The average hides it, and the maximum shows it.

Read that panel the way an on-call engineer would. The KV (key-value) cache is the memory where an inference engine keeps the working state of each running request, so a full cache means the engine has no room for more work. A healthy average can sit on top of one pod that is out of room. The question to ask is which pod is full, not what the mean looks like.

*Systems Performance*, in its chapter on methodologies, defines utilization as how busy a resource is and saturation as the degree to which it has queued work it cannot service. The USE method checks errors first, then saturation, because any level of saturation can be an issue. For an inference engine, KV cache usage is utilization. The waiting queue is saturation. The vLLM metrics design page lists both as gauges: `vllm:kv_cache_usage_perc` and `vllm:num_requests_waiting`. Mapping them to utilization and saturation is my reasoning, not a vLLM statement.

The difference matters in practice. A pod that is busy with an empty queue is working as designed. A pod with a queue behind it is in trouble, even when its utilization number looks similar to the busy pod next to it.

A gauge needs gauge functions. A gauge is a value that rises and falls on its own, such as a queue length, so it is not a counter. `rate` over a gauge that holds at 7 returns zero and says the queue is empty, which is wrong, because the queue still has work in it. Use the value itself, `avg_over_time`, `max_over_time`, or `deriv` when you want the trend. `deriv` gives the slope of a gauge, which answers the question of whether the queue is growing.

Grafana's best-practice page names two methods. USE suits hardware resources, such as a GPU or a disk. RED suits services, and it stands for request rate, errors and duration. The page says to alert on symptoms rather than causes, so a user-facing alert should fire on errors or latency, not on one internal number. A good inference dashboard therefore has a RED row for the gateway and a USE row for the engine, with saturation next to every utilization panel. It also says to avoid dashboard sprawl and to use variables and templates for consistency, so one panel can serve every model.

**Every utilization panel needs a saturation panel beside it, and fleet panels should show the worst pod.**

#### 6. Staleness, absent and silent alerts

Imagine a Tuesday night when one exporter stops reporting. An exporter is a small program that turns a system's numbers into metrics that Prometheus can read. The error panel goes blank, nobody is paged, and in the morning the team finds the errors were climbing the whole time. An alert never fires because the metric stopped existing. This is the quietest failure in monitoring, and it deserves more attention than the loud ones.

The docs say a series is marked stale when a scrape or rule evaluation no longer returns it, and that queries then return no value for it. Without a stale marker the lookback applies, five minutes by default. So a vanished series does not make a query return zero. It makes it return nothing. An alert on `errors > 0` cannot fire when the errors series is gone, because there is no value left to compare with the threshold.

The function `absent` returns a one-element vector when its argument is empty. The docs say it is useful when no series exists for a metric name and label combination. The trap is scope. `absent(up{job="vllm"})` fires only when every vllm target is gone. In the test, one of two pods disappears and `absent` returns nothing. The fix for partial loss is to count: `count(up{job="vllm"}) < 2`. The test returns 1 for that. The count sees the loss that `absent` cannot see, because `absent` only looks for total silence.

Two layers belong together. `up == 0` catches a target that exists but cannot be scraped. A count catches series that vanished. `absent` catches a total blackout. None of the three covers all the cases alone, so use them together.

**Pair every "no data" risk with a count or an absent alert, and test it by deleting the series.**

#### 7. Joins: on, ignoring and group_left

Suppose you want vLLM queue depth shown by node. The node name lives on `kube_pod_info`, not on the vLLM metric. The two series share a pod label, so you join them with `on (pod)`.

Prometheus matches one series to one series by default. If one side has several series per pod, for example one per engine, the join is many-to-one. The query then fails, and the real error from `promtool` is: "multiple matches for labels: many-to-one matching must be explicit (group_left/group_right)". promtool is the Prometheus command-line checker. The error is honest. It tells you the matching is ambiguous and asks you to say which side has the many. The fix names the many side. With `group_left (node)` the result keeps every left series and copies the node label from the right.

The safe habit is to know which side is many before you write the join. The side that has more series is the one `group_left` points at. When the right side has duplicate series for one pod, you get the same error from the other direction, and the fix is to fix the data, not the query. A join that needs a hack to run is usually telling you the labels are wrong upstream.

**Name the many side, copy only the labels you need, and check that the one side really is one.**

#### 8. Alert rules: for, flapping and keep_firing_for

Picture a queue that spikes for a few seconds every time a batch of requests lands. A person who gets paged for every spike will stop trusting the pager. An alert without a `for` clause becomes active on the first evaluation, as the docs say, so one noisy sample pages a person. A `for` clause holds the alert in the pending state until it has been active for the whole duration.

The opposite problem is flapping. When a metric hovers around the threshold, the alert resolves and fires again, and every flip sends a notification. The `keep_firing_for` clause tells Prometheus to keep the alert firing for a stated time after the condition was last met. The docs say it prevents flapping and false resolutions caused by data gaps.

The rules test in this part feeds queue depth with two short spikes and a long plateau. The alert without `for` fires at the first spike at minute two. The fixed alert stays quiet through both spikes, fires during the plateau, and keeps firing for three minutes after the queue drains. You can read the difference on the timeline. The first alert is a pager that rings for nothing, and the second one rings for the long problem and then stops cleanly.

A burn-rate alert from the SLO topic can skip `for` because its two windows already filter noise. Everything else should have one.

**Use for to ignore blips and keep_firing_for to stop flapping, and say why when you leave either out.**

#### 9. Alertmanager: grouping, inhibition and routing

The pager rings forty times in a minute because one pod failure trips twenty alerts. The fix is not in Prometheus. It is in Alertmanager, the component that receives alerts from Prometheus and decides who hears about them and when.

Alertmanager's docs describe three tools. Grouping puts alerts of similar nature into one notification. Inhibition suppresses certain alerts when others are already firing. Silences mute alerts for a time. A routing tree in the config file sets the grouping, the timing and the receivers.

The configuration reference gives the defaults. `group_wait` is 30 seconds, how long to wait before the first notification for a new group. `group_interval` is 5 minutes, the wait before further notifications for the same group. `repeat_interval` is 4 hours. Group by `[cluster, model]` and a burst of different alert names for one model becomes one page. The grouping key is the set of labels that decide which alerts travel together.

Inhibition needs care. The docs recommend choosing source and target matchers so an alert never matches both sides, which makes rules easier to reason about. The config below says a missing-targets alert silences the symptom alerts for the same cluster, and a page silences tickets for the same model. Read it as two sentences in code. If the first condition is firing, the symptoms in that cluster are quiet. If a page is firing for a model, the tickets for that model are quiet.

```yaml
# code/part20/c25_alertmanager.yml
# Alertmanager config for the PromQL part. Check: amtool check-config c25_alertmanager.yml
# The webhook URLs are placeholders. Replace them with your real receivers.
route:
  receiver: ticket
  # One notification per model and cluster, however many alertnames fire for it.
  group_by: [cluster, model]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 12h
  routes:
    - matchers: ['severity="page"']
      receiver: pager
      repeat_interval: 4h
    - matchers: ['severity="ticket"']
      receiver: ticket
inhibit_rules:
  # Scrape failure on the whole job explains the symptom alerts. Source and target
  # alertnames are disjoint so no alert can inhibit itself.
  - source_matchers: ['alertname="VllmTargetsMissing"']
    target_matchers: ['alertname=~"ErrorRatioHigh|KVCacheSaturated|QueueDeep"']
    equal: [cluster]
  # A page for a model silences tickets for the same model.
  - source_matchers: ['severity="page"']
    target_matchers: ['severity="ticket"']
    equal: [cluster, model]
receivers:
  - name: pager
    webhook_configs:
      - url: http://pager-bridge.example.invalid/hook
  - name: ticket
    webhook_configs:
      - url: http://ticket-bridge.example.invalid/hook
```

`amtool check-config` passes this file. amtool is the Alertmanager command-line tool. The routing test script checks three alerts land in the right receivers. Running it is a cheap way to catch a route that sends pages to a ticket queue before a real night shift discovers it.

```bash
# code/part20/c25_route_check.sh
#!/usr/bin/env bash
# Routing checks for c25_alertmanager.yml. Needs amtool on PATH. Exits 1 on any mismatch.
set -u
cfg="$(dirname "$0")/c25_alertmanager.yml"
fail=0
expect() {  # expect <receiver> <label>...
  want=$1; shift
  got=$(amtool config routes test --config.file="$cfg" "$@" 2>/dev/null)
  if [ "$got" = "$want" ]; then echo "ok   $* -> $got"; else echo "FAIL $* -> $got (want $want)"; fail=1; fi
}
expect pager severity=page model=m1 cluster=c1
expect ticket severity=ticket model=m1
expect ticket alertname=Unlabelled
exit $fail
```

**Group by what a person acts on, inhibit symptoms when a cause is firing, and keep source and target matchers disjoint.**

#### 10. Recording rules and naming

A dashboard takes eight seconds to load because every refresh runs a heavy `histogram_quantile` over a week of data. Nobody can wait eight seconds for a p99 during an incident. The fix is to precompute the expensive expression once, on a schedule, and let the dashboard read the result. That is what a recording rule does.

The Prometheus naming guide says rules should be of the general form `level:metric:operations`. The level is the aggregation level and the labels of the output. The metric name stays unchanged except for stripping `_total`. The operations list names what was applied, newest first. It also says always to specify a `without` clause with the labels you aggregate away.

So `model:gateway_errors:rate5m` is a sum by model of the rate over five minutes of `gateway_errors_total`. The name tells a reader what is inside without opening the rule. A name like `errors_ratio` tells nothing, and the linter used in the source flags it.

Here is the rule file of correct patterns. It keeps `le` in the bucket rule, divides sums for the ratio, records the worst pod for saturation, and gives every alert a `for`. Read it from the top. The recorded series are built in layers, and each layer is a clean input for the next one.

```yaml
# code/part20/c25_trap_rules.yaml
# Rules that avoid the traps in the PromQL part. Metric names gateway_* and req_seconds_*
# are this chapter's own design. vllm:* names are from the vLLM metrics design doc.
# Assumes a 30 s scrape interval, so every range is at least 4 scrapes (2m).
groups:
  - name: c25_recording
    interval: 30s
    rules:
      # level:metric:operations. Rate first, then sum. Numerator and denominator
      # are summed separately and then divided.
      - record: model:gateway_requests:rate5m
        expr: sum by (model) (rate(gateway_requests_total[5m]))
      - record: model:gateway_errors:rate5m
        expr: sum by (model) (rate(gateway_errors_total[5m]))
      - record: model:gateway_errors:ratio_rate5m
        expr: model:gateway_errors:rate5m / model:gateway_requests:rate5m
      # Keep le when summing buckets, or histogram_quantile has nothing to read.
      - record: model_le:req_seconds_bucket:rate5m
        expr: sum by (model, le) (rate(req_seconds_bucket[5m]))
      - record: model:req_seconds:p99
        expr: histogram_quantile(0.99, model_le:req_seconds_bucket:rate5m)
      # Saturation: the worst pod, not the average.
      - record: model_name:vllm_kv_cache_usage_perc:max
        expr: max by (model_name) (vllm:kv_cache_usage_perc)
  - name: c25_alerts
    rules:
      - alert: QueueDeep
        expr: gateway_queue_depth > 500
        for: 5m
        keep_firing_for: 3m
        labels: {severity: ticket}
        annotations:
          summary: "{{ $labels.model }} queue deeper than 500 for 5m"
      - alert: ErrorRatioHigh
        expr: model:gateway_errors:ratio_rate5m > 0.05
        for: 5m
        labels: {severity: page}
        annotations:
          summary: "{{ $labels.model }} error ratio above 5%"
      - alert: VllmTargetsMissing
        expr: absent(up{job="vllm"})
        for: 5m
        labels: {severity: page}
        annotations:
          summary: "no vllm targets are being scraped"
      - alert: VllmPodDown
        expr: up{job="vllm"} == 0
        for: 2m
        labels: {severity: ticket}
        annotations:
          summary: "{{ $labels.pod }} is not scrapable"
      - alert: KVCacheSaturated
        expr: |
          model_name:vllm_kv_cache_usage_perc:max > 0.95
          and on (model_name)
          sum by (model_name) (vllm:num_requests_waiting) > 0
        for: 10m
        labels: {severity: page}
        annotations:
          summary: "{{ $labels.model_name }} KV cache full and requests are queueing"
```

`promtool check rules` reports 11 rules found. The test file covers the alerts and one recorded quantile. A passing check tells you the syntax is right. It does not tell you the query means what you intended, which is why the test file exists as a second step.

**Name every rule level:metric:operations, and record the expensive expression once instead of running it in every panel.**

#### 11. Offset, subqueries and what they do to time

Week-over-week comparison is a classic panel. Today's p99 sits next to the p99 from the same hour a week ago, so a regression is obvious at a glance. The query needs `offset`, and the position of that word matters.

The docs say `offset` must follow the selector immediately. Writing `rate(x[5m]) offset 1h` is a parse error, and `promtool` says so: "offset modifier must be preceded by an instant vector selector or range vector selector or a subquery". The correct form is `rate(x[5m] offset 1h)`, with the offset inside the bracket that holds the selector. The docs also warn that a negative offset looks ahead of the evaluation time, which means the query reads data that has not happened yet from the point of view of the panel.

A subquery runs an instant query repeatedly over a range, and its resolution defaults to the global evaluation interval. It is useful for functions that need a range, such as the maximum of a rate over an hour. It is also the tool that makes the sum-first trap in idea 3 possible, so treat any `rate(sum(...)[5m:1m])` as suspect. The expression looks harmless, and it hides a reset in exactly the way idea 3 described.

**Put offset on the selector, and use a subquery only when you can say what resolution it samples at.**

#### 12. Cardinality: the cost behind every label

A new label named `request_id` ships on a Friday afternoon. By Monday Prometheus is out of memory. Cardinality means the number of distinct series. Every distinct value makes a new series, and a histogram makes many series per value. The label looked like one extra dimension. In fact it multiplied everything by the number of requests.

*Production Kubernetes*, in its chapter on observability, warns that overusing labels makes resource use untenable and points to the instrumentation guide. The arithmetic is the lesson. A histogram with 10 finite buckets has 13 series per label set, counting `+Inf`, `_sum` and `_count`. With 20 models and 1,000 tenants that is 260,000 series. Those counts are my assumed inputs, not a Nebius figure. A single request ID label multiplies that by the number of requests.

Keep user, request and prompt identifiers out of metric labels. They belong in logs and traces, where one line per request is the normal shape of the data. The pipeline architecture topic covers how a pipeline controls cardinality at scale, and the SLO topic covers the page-by-model, ticket-by-tenant split.

**Label metrics by things you can count on one hand, and put identifiers in traces.**

#### 13. Tracing a streaming request

A user says the answer started late. The gateway shows a healthy p50 and the engine shows a healthy queue. p50 is the median, the value that half of requests beat. Both dashboards look fine, so neither one explains the complaint. You need to see one slow request end to end, from the moment it entered the gateway to the moment its last token left.

The OpenTelemetry docs define a span as a unit of work or operation. Context propagation, in their words, is the core concept that enables distributed tracing. The W3C Trace Context specification defines the `traceparent` header as version, trace ID, parent ID and trace flags, with fields of 2, 32, 16 and 2 hex characters. The least significant bit of the flags is the sampled bit. Each service reads the header, creates a child span, and passes a new header to the next hop. The header is the thread that ties the spans of one request together.

A streaming request is awkward because the HTTP status is sent early and the work continues for seconds. The 200 goes out before the first token, and the tokens keep coming after it. A design that I think works, and that Nebius has not published, is below. Treat it as my reasoning, except where the table says what vLLM v0.32.0 does.

| Span | Kind | Lives until | Attributes and events |
|---|---|---|---|
| Gateway request | server | last token or abort | model, status, finish reason, token counts, event `first_token` |
| Router decision | internal | replica chosen | replica, retries, queue depth seen |
| Engine request | server | last token | queue wait, prefill and decode times as attributes. vLLM v0.32.0 sets these on one span. It does not emit a preemption event. |

Two rules make this work. The gateway span stays open until the stream ends, and its status is set to Error if the stream fails after a 200 was sent. Without that rule, the trace says success for a request the user saw break in the middle. The OTel docs say status takes one of three values, Unset, Error or Ok. Put the first-token moment on the span as an event, because a span event is a structured log message on a span. Prefill is the step where the model reads the prompt. Decode is the step where it writes the answer, one token at a time.

vLLM documents tracing through the flags `--otlp-traces-endpoint` and `--collect-detailed-traces`. This comes from the v0.32.0 source, the version pinned in the vLLM version topic. The first flag sets the OTLP target, which is the address where the traces are sent. OTLP is the standard protocol for sending telemetry. The second takes `model`, `worker` or `all`, needs the first flag, and the source warns it can be costly or blocking. With tracing on, the output processor emits one span named `llm_request` when a request finishes. It has kind SERVER and takes its parent from the incoming trace headers. Its attributes are time to first token, end-to-end time, time in queue, prefill, decode and inference time, token counts, request ID and some sampling parameters. So the engine hop gives you one span with timing attributes, not child spans for queue, prefill and decode. Plan your dashboards around that shape.

**One span per hop, the gateway span covers the whole stream, and failure after the 200 must set span status.**

#### 14. Sampling and joining traces to metrics

At high volume you cannot keep every trace. Storing each one costs money and attention, and most of them show a request that went fine. The question is which traces to keep. The OTel docs split sampling into two approaches, and the choice between them is a trade-off that you need to explain in your own words.

Head sampling decides as early as possible. It is simple and efficient, but it cannot guarantee that a trace containing an error is kept, because the decision was made before the error happened. Tail sampling decides after it sees all or most of the spans and can keep slow or failed traces. The docs call it harder to implement and operate, because it needs stateful components handling large volumes. The Collector includes a Tail Sampling Processor. The Collector is the OpenTelemetry service that receives, processes and sends telemetry.

The join between metrics and traces is the exemplar. The Prometheus feature-flag page says OpenMetrics lets scrape targets attach exemplars, and a common use is trace IDs. OpenMetrics is the text format that Prometheus scrapes. The flag is `--enable-feature=exemplar-storage`. The page says an exemplar with only a trace ID uses roughly 100 bytes in memory, in a fixed-size circular buffer. In Grafana, you add an exemplar link on the Prometheus data source settings. Choose an internal link to a tracing data source, or an external URL, and set the label name that holds the trace ID, often `trace_id` or `traceID`. Then switch on the Exemplars toggle in the query editor. Exemplars do not work with instant queries.

With an exemplar on a slow bucket you go from the panel to one trace. In that trace you find the trace ID, and in logs you search the same ID. Put `trace_id` on every log line from the gateway and the engine. That one habit lets you walk from a red bar on a graph to the exact request that made it red.

**Keep errors and slow traces with tail sampling, attach trace IDs to exemplars and logs, and never put them in labels.**

### How to answer out loud

Picture the end of the round, when the interviewer asks you to walk through each answer again in your own words. Each of these answers is written to be said, not read. Say it once aloud, then listen for the place where you stumbled. That stumble is usually a missing sentence about why.

#### Question 1: "What is wrong with a p99 panel that averages across pods?"

Picture the interviewer nodding at the panel and waiting for your first sentence. Start with what the average does, because that is where the bug lives. Percentiles do not add and do not average, because each one hides how many requests stand behind it. Use the example to make it concrete. Two pods, one busy with p99 0.95 s and one idle with p99 1.99 s, give an average of 1.47 s, while the true p99 is 0.99 s. Then give the fix in order: rate the buckets, `sum by (le)`, and take `histogram_quantile` once. Expect the follow-up on bucket resolution, and answer that interpolation is only as good as your bucket boundaries.

#### Question 2: "Explain rate versus irate and how you pick a window."

Picture the interviewer asking why your alert and your graph use different functions. Open with the rule: rate for alerts, irate for fast graphs. Explain that irate uses the last two samples, so it reacts to the newest moment and forgets the burst before it. Then give the window: at least four scrape intervals, so a 30-second scrape needs two minutes. Mention that Grafana's `$__rate_interval` does this when the data source scrape setting is right. Expect the follow-up about a wrong default scrape setting in Grafana returning no data.

#### Question 3: "The alert never fired during the outage. Why?"

Picture the question a manager asks after an outage: why did nobody get paged? Say you check three things in order, because each check rules out one layer. Did the series disappear and leave the expression empty? Was there a `for` that was longer than the outage? Did Alertmanager inhibit it? Describe the stale marker and the five-minute lookback, since they explain why a vanished series gives nothing rather than zero. Offer the three-layer fix: `up == 0`, a count of expected series, and `absent` for blackout. Expect to be asked how you would test it, and answer with `promtool test rules` and a deleted series.

#### Question 4: "Pager noise is too high. What do you change?"

Picture an on-call engineer who was paged over and over for one incident. Start from the person: one page per thing they must act on. Group by cluster and model, inhibit symptoms under a cause alert, add `for` and `keep_firing_for`, and route tickets away from the pager. Quote the defaults, 30 s, 5 m and 4 h. Name the trade-off: a longer `group_wait` delays the first page, so you are choosing a small delay over a flood. Expect a follow-up on how you avoid hiding a real second incident behind an inhibition, and answer that the inhibition only covers the same cluster, and for the page rule the same model.

#### Question 5: "How would you trace a streaming request?"

Picture the interviewer sketching three boxes on a whiteboard and asking you to finish the picture. Draw gateway, router, engine. Say the header carries the context from one hop to the next. Say the gateway span covers the whole stream and carries a first-token event. Say tail sampling keeps errors and slow traces, because it decides after it has seen the spans. Say exemplars link a slow bucket to a trace. Label the design as yours, not Nebius's, so the interviewer can tell which parts are published and which are your reasoning.

### Worked scenarios

Picture three pages arriving during the same on-call shift, each one with a symptom that looks simple. Each scenario below is a short case file. It starts with the symptom, walks through the evidence in the order you would check it, and ends with the sentence you would say. The numbers come from the source's own tests and runs, so you can check them yourself.

#### Scenario 1: The flat p99

A dashboard shows p99 TTFT at 0.4 seconds. Customers say it is slow. The panel query is the average of per-pod quantiles.

The panel is the first suspect, not the users. Start by asking what the panel computes. Here it averages a percentile from each pod, which is the trap from idea 4.

First rerun it as the fleet quantile. Sum the bucket rates by model and le, then apply the quantile once. Then check bucket coverage. If the SLO limit is 1 second and no bucket sits near it, interpolation is coarse. Finally check traffic skew. If one pod gets most requests, the average hides it.

Run the linter on the old query. The linter is a small script in the source, and it reports P003 for averaging a quantile. The answer is the `sum by (le)` form, which the exercise test shows gives 0.99 where the average gave 1.47. The two numbers tell the same story as the busy and idle pods in idea 4, now on a dashboard you can actually see.

#### Scenario 2: The silent outage

One of four vLLM pods crashes at night. The error ratio alert stays quiet because requests moved to other pods. The `absent` alert is quiet too.

Notice that both alerts are quiet for good reasons. Nothing is wrong with the traffic that is still arriving. The failure is a shrinking fleet, and neither alert was written to notice a shrinking fleet.

The first alert is right: no errors exist. The `absent` alert is quiet because three pods still report. Add `up == 0` for two minutes and a count below four. The test in this part deletes one of two pods and shows `absent` empty and the count returning 1. The count is the alert that matches this outage, because it counts what should be there.

Also make the router alert on lost capacity, since the loss shows up as saturation on the survivors. That is the inference routing topic.

#### Scenario 3: Forty pages for one cause

A node fails. Scrape targets go away, the error ratio rises, KV cache saturates on the survivors and a queue alert fires.

Count the alerts before you count the pages. Several alerts all come from one cause, the failed node. The goal of the Alertmanager config is to turn that pile into one clear message that tells the on-call person what to look at first.

The Alertmanager config groups by cluster and model, so alerts for one model arrive as one notification. The inhibition rule silences symptom alerts while `VllmTargetsMissing` fires in the same cluster. The page rule silences tickets for the same model. The routing script confirms the pages go to the pager. The source ran this against Alertmanager 0.35.0 in a throwaway container, and the grouping and inhibition behaved as described.

### The 15 exercises: what is wrong with this query

Picture a pull request that changes one line of a dashboard query and claims the panel is now correct. Each exercise below is that kind of change, with the bad query, the reason it fails and the fix. The status line says how it was checked. "Test" means `promtool test rules` passed with the bad and fixed query asserted. "Lint" means the linter flags the bad one.

| # | Bad query | What is wrong | Fix | Checked |
|---|---|---|---|---|
| 1 | `rate(gateway_requests_total[30s])` | Range holds one scrape at 30 s, so the result is empty | `[2m]` | Test, lint P001 |
| 2 | `irate(gateway_errors_total[5m]) > 1` | Uses the last two samples and misses the burst | `rate(...[5m])` | Test, lint P005 |
| 3 | `x - x offset 10m` | Goes negative after a restart | `increase(x[10m])` | Test |
| 4 | `rate(sum(x)[5m:1m])` | Sum hides one pod's reset, 1.38 versus 1.79 | `sum(rate(x[5m]))` | Test, lint P004 |
| 5 | `histogram_quantile(0.99, sum by (pod) (rate(b[5m])))` | `le` removed, empty result | `sum by (le)` | Test, lint P002 |
| 6 | `avg(histogram_quantile(0.99, sum by (pod, le) ...))` | Average of p99s is 1.47, true p99 is 0.99 | Merge buckets, one quantile | Test, lint P003 |
| 7 | `absent(up{job="vllm"})` | Silent when one of two pods is gone | `count(up{job="vllm"}) < 2` | Test |
| 8 | Alert `queue > 500`, no `for` | Pages on a single spike | `for: 5m`, `keep_firing_for: 3m` | Rules test, lint P008 |
| 9 | `waiting * on (pod) kube_pod_info` | Many-to-one error | add `group_left (node)` | Test, ran the error |
| 10 | `sum(rate(errors[5m])) > 1` with `$labels.model` | Aggregation drops the label the annotation uses | `sum by (model)` | Rules test, lint P010 |
| 11 | `increase(restarts[10m]) == 1` | Extrapolated value is 1.11 | `> 0` | Test |
| 12 | `rate(x[5m]) offset 1h` | Parse error | `rate(x[5m] offset 1h)` | Ran the error |
| 13 | `rate(vllm:num_requests_waiting[5m])` | Rate of a gauge, returns 0 for a steady queue of 7 | `avg_over_time(...)` | Test, lint P006 |
| 14 | `avg(vllm:kv_cache_usage_perc)` | Shows 0.53 while one pod is at 1 | `max(...)` | Test |
| 15 | `avg(errors_rate / requests_rate)` | Averages a ratio, 0.25 versus 0.002 | Sum both, then divide | Test, lint P007 |

The linter is regex-level. It cannot parse PromQL, so it misses nested cases and can misfire on names. The excerpt below shows the histogram rule, which is the one the interviewer most often has in mind. Read it as a rule about the `le` label. If the aggregation inside `histogram_quantile` has a `by` list without `le`, the rule raises an error.

```python
# excerpt from code/part20/c25_promql_lint.py (P002)
m = re.search(AGG + r"\s*(?:(by|without)\s*\(([^)]*)\)\s*)?\(", arg)
if m:
    mode, labels = m.group(1), m.group(2) or ""
    has_le = bool(re.search(r"\ble\b", labels))
    if not mode:
        add("P002", "error", "aggregation with no by() inside histogram_quantile drops the le label")
    elif mode == "by" and not has_le:
        add("P002", "error", "aggregation by() inside histogram_quantile does not keep le")
```

The test data behind the numbers is in a file that the source keeps separately. It is longer than 120 lines, so only one group is shown here. Read the group as a small story. The counter climbs, resets to zero, and climbs again, and the test checks what each query says about that story.

```yaml
# excerpt from code/part20/c25_exercises_test.yaml (E3)
  - name: E3 subtracting a counter breaks on a restart
    interval: 1m
    input_series:
      - series: 'queue_processed_total{pod="a"}'
        values: '0+10x10 0+10x10'
    promql_expr_test:
      - expr: queue_processed_total{pod="a"} - queue_processed_total{pod="a"} offset 10m
        eval_time: 15m
        exp_samples:
          - labels: '{pod="a"}'
            value: -10
      - expr: increase(queue_processed_total{pod="a"}[10m])
        eval_time: 15m
        exp_samples:
          - labels: '{pod="a"}'
            value: 88.88888888888889
```

### Drill questions

Picture the interviewer reading the questions one at a time, with no notes in front of you. Answer each one in your own words first, then open the answer and compare.

<details><summary>1. Why does rate over a range equal to one scrape interval return nothing?</summary>

The range holds a single sample, and a slope needs two. The range is left-open, so a sample exactly at its start is excluded. Use at least four scrape intervals.
</details>

<details><summary>2. What does irate use, and when is it a trap?</summary>

It uses the last two data points. It suits graphs of fast counters. In alerts it misses bursts and makes flapping.
</details>

<details><summary>3. Why do you take rate before sum?</summary>

Rate repairs counter resets per series. Summing first hides a reset in the total. In the test the sum-first form gave 1.38 and the correct form 1.79.
</details>

<details><summary>4. What must sum keep before histogram_quantile?</summary>

The `le` label. Write `sum by (le)` or add it to your other labels. Without it the result is empty.
</details>

<details><summary>5. Why is averaging p99 across pods wrong?</summary>

A percentile ignores how many requests stand behind it. Merge the buckets and take one quantile. The example gave 1.47 for the average and 0.99 for the true value.
</details>

<details><summary>6. When does absent fire, and what does it miss?</summary>

It fires when the whole selector returns nothing. It misses the loss of one of several series. Use a count of expected series for that.
</details>

<details><summary>7. What does for do, and what does keep_firing_for do?</summary>

`for` keeps the alert pending until the condition has held that long. `keep_firing_for` keeps it firing for a time after the condition stops. Together they stop one-sample pages and flapping.
</details>

<details><summary>8. What are the Alertmanager defaults for group_wait, group_interval and repeat_interval?</summary>

30 seconds, 5 minutes and 4 hours. They come from the Alertmanager configuration reference.
</details>

<details><summary>9. How do you name a recording rule?</summary>

`level:metric:operations`. The level is the aggregation labels, the metric loses `_total`, and the operations list the newest first.
</details>

<details><summary>10. What does a traceparent header carry, and what does the sampled flag mean?</summary>

Version, trace ID, parent ID and trace flags. The lowest bit says the caller may have recorded trace data.
</details>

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

Cases 1 and 2 cover Terraform. Cases 3 and 4 cover Terraform drift and PromQL. Cases 5 and 6 cover Kubernetes. Commands marked `(not run in the source)` were not run against a live system in the source material. Check their flags on your own system before you use them in the round. The full list is at the end of this section.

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

1. Write the error rate as ratio of two summed rates, not a rate of a ratio. Start with `sum(rate(gateway_errors_total[5m]))` and `sum(rate(gateway_requests_total[5m]))`.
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

The fix: For a memory kill, check the usage against the limit and fix the limit, the leak, or the batch size, as in drill 3. For a probe kill on a slow loader, add a startup probe sized to the measured load time and keep liveness strict after it. Change the deployment through the normal pipeline or with a reviewed manifest, not by editing the live object. After the change, watch the restart count for at least ten minutes. The restart count should stop climbing. If it climbs again, the cause is not fixed.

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

### Not verified here

The source notes did not run the commands below against a live cluster, Terraform state or Prometheus server. Check their flags and output on your system before you rely on them in the round.

- `kubectl` commands in Part 1 and in cases 5 and 6, including `kubectl get endpointslices -l kubernetes.io/service-name=...`, `kubectl rollout undo`, `kubectl rollout history` and the jsonpath query. The drill outputs are teaching data.
- `terraform plan -out=plan.bin`, `terraform show plan.bin`, `terraform plan -refresh-only`, `terraform plan -detailed-exitcode`, `terraform force-unlock <LOCK_ID>` and `terraform state rm` in Part 2 and cases 1 to 3. The flags are named in the Terraform docs cited in the source, but the source did not run them against a Nebius state.
- The Nebius provider schema items, including `nebius_quotas_v1_quota_allowance`, the `sensitive` object, `use_lockfile` on a Nebius endpoint and the node group strategy defaults. The source read the provider docs and schema but did not apply them to a live project.
- The plan risk checker, the routing script, the lint script and the test file. These are named in the source and are not included here. Their outputs are quoted from the source run only.
- The PromQL exercise results, such as 1.38 against 1.79 and 1.47 against 0.99. They come from the source's test file and are not a live Prometheus run.
- The vLLM tracing flags `--otlp-traces-endpoint` and `--collect-detailed-traces` and the `llm_request` span shape. The source read them from the v0.32.0 source code.
- The `triage` helper, which is named in the source and is not included.
- The statement that the Amsterdam loop opens with Linux troubleshooting, and the 30-minute incident stage. These are single candidate reports, not published facts about the loop.
- Book chapter numbers, such as Production Kubernetes chapter 6 and Terraform Up and Running chapter 4. The source gave these numbers and the chapter numbers were not checked against the printed books.
- The source's reference to "chapter 5" in the Terraform material is ambiguous. This chapter says "the Terraform material in the source" instead.
