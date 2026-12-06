import json
V='part-20-nebius-sre-interview/'
def ch(f,drop=()): return {"file":V+f,"drop":list(drop)}
files=[
("nebius-prelim/01-the-loop-and-the-role.md","ph-n20-01","The Nebius loop and the role","1. The loop and the role",1,"What the Nebius SRE interview tests, how it runs, and the job posting line by line.",[
 ch("01-the-nebius-loop-and-how-to-use-this-volume.md",["The official reading list","A reader's map","The Nebius architecture block"]),
 ch("02-the-role-in-one-page-the-job-posting-line-by-line.md",["Sister Nebius SRE roles"])]),
("nebius-prelim/02-linux-triage-files-and-syscalls.md","ph-n20-02","Linux triage, files, descriptors and syscalls","2. Triage, files, syscalls",2,"Triage method for a sick Linux box, then file descriptors, strace, disk full puzzles and permission checks.",[
 ch("03-triage-method-for-a-sick-linux-box.md"),ch("04-files-descriptors-syscalls-and-permissions.md",["Explicitly labelled inferences","Not verified"])]),
("nebius-prelim/03-cpu-memory-disk-and-network.md","ph-n20-03","CPU, memory, disk and network debugging","3. CPU, memory, disk, network",3,"Load, run queue, throttling, memory and OOM, disk latency, and network debugging from socket to switch.",[
 ch("05-cpu-memory-disk-and-the-scheduler.md",["Pinned memory and why GPU","Scenario 6. Pinned memory"]),ch("06-network-debugging-from-socket-to-switch.md")]),
("nebius-prelim/04-the-console-round.md","ph-n20-04","The console round: text tools, systemd, everyday operations","4. The console round",4,"Pipelines, percentiles, journald and systemd, processes and signals, cron, and safe Bash, with worked tasks.",[
 ch("07-the-console-round-text-tools-systemd-and-everyday-operations.md",["Explicitly labelled inferences","Not verified"])]),
("nebius-prelim/05-the-coding-round.md","ph-n20-05","The coding round: patterns and complexity","5. The coding round",5,"What to expect in the coding round, algorithm patterns for SRE-flavoured problems, and complexity.",[
 ch("08-the-coding-round-what-to-expect-and-how-to-perform.md"),ch("09-algorithm-patterns-for-sre-flavoured-problems.md"),ch("10-complexity-latency-numbers-and-measuring-your-own-code.md")]),
("nebius-prelim/06-coding-practice-set.md","ph-n20-06","Coding practice set: 40 problems","6. Coding practice set",6,"Forty practice problems with tested solutions.",[
 ch("11-coding-practice-set-40-problems-with-tested-solutions.md")]),
("nebius-prelim/07-kubernetes-terraform-promql.md","ph-n20-07","Kubernetes drills, Terraform and PromQL traps","7. Kubernetes, Terraform, PromQL",7,"Kubernetes failure drills, Terraform for resilient clusters, and PromQL, Grafana and tracing traps.",[
 ch("23-kubernetes-failure-drills-for-gpu-platforms.md"),ch("24-terraform-for-resilient-gpu-clusters.md"),ch("25-promql-grafana-and-tracing-traps.md")]),
("nebius-prelim/08-post-mortems-and-on-call.md","ph-n20-08","Post-mortems, on-call and incident leadership","8. Post-mortems and on-call",8,"Running incidents, writing post-mortems and on-call practice.",[
 ch("27-post-mortems-on-call-and-incident-leadership.md")]),
]
spec=[{"out":o,"id":i,"title":t,"label":lb,"pos":pos,"desc":d,"chapters":c} for (o,i,t,lb,pos,d,c) in files]
json.dump(spec,open('spec_v20.json','w'),indent=1)
