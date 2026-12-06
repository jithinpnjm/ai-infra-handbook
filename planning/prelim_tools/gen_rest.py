import json
def mk(P):
    def ch(f,drop=()): return {"file":P+f,"drop":list(drop)}
    return ch
py=mk('part-03-python/'); au=mk('part-04-automation/'); op=mk('part-17-operations/')
files=[
("python/01-python-core-and-idioms.md","ph-py-01","Python core, data model and idioms","1. Core and idioms",1,"How Python runs, core types and collections, comprehensions, generators and idiomatic Python.",[
 py("01-python-core-types-control-flow-functions.md",["Infrastructure patterns","Documentation, introspection and benchmarking","Files (preview)"]),
 py("03-idiomatic-python-the-data-model-comprehensions-generators.md",["Text versus bytes","Infrastructure examples","Lab"])]),
("python/02-classes-typing-and-structure.md","ph-py-02","Classes, dataclasses, typing and modules","2. Classes, typing, modules",2,"Classes and dataclasses, type hints, modules, packages and virtual environments.",[
 py("04-classes-dataclasses-typing-and-protocols.md",["Operator overloading","Design guidance for infrastructure","Lab"]),
 py("02-modules-packages-virtual-environments-and-packaging.md",["Python packaging on GPU","Containers and system integration","Plugins and entry points","Packaging your own code","Lab"])]),
("python/03-scripting-and-concurrency.md","ph-py-03","Errors, files, subprocess and concurrency","3. Scripting and concurrency",3,"Exceptions, logging, files, subprocess, robust scripts, threads, processes and asyncio.",[
 py("05-errors-files-text-and-bytes-subprocess-and-system-scripting.md",["Text, bytes and encodings in practice","Lab"]),
 py("06-concurrency-threads-processes-and-asyncio.md",["Lab"])]),
("iac/01-ansible.md","ph-iac-01","Ansible","1. Ansible",1,"How Ansible works, inventory and variables, playbooks and idempotency, handlers and error handling, roles, debugging and Vault.",[
 au("03-ansible-from-zero-what-it-is-how-it-works-installation-and-ad-hoc-comm.md",["Installation and versions","Setting up a local test","Install on the control node","Prepare targets","Lab"]),
 au("05-ansible-inventory-hosts-groups-dynamic-inventory-and-variables.md",["Script and custom plugins","Source of truth for GPU fleets","Designing inventory for GPU clusters","Runtime grouping","Lab"]),
 au("06-ansible-playbooks-tasks-modules-idempotency-and-check-mode.md",["Walkthrough from","Platform and domain modules","Worked example: a safe driver","Lab"]),
 au("07-ansible-variables-facts-templates-and-filters.md",["Example 1","Example 2","Example 3","Example 4","Security of variables and templates","Custom (local) facts","Lab"]),
 au("08-ansible-handlers-conditionals-loops-blocks-and-error-handling.md",["Lab"]),
 au("10-debugging-ansible-playbooks.md",["Performance debugging","Debugging at scale and in CI","Lab"]),
 au("11-ansible-roles-and-collections.md",["Galaxy, requirements","Collections","Repository layout","Role patterns specific to GPU","Example: a compact role","Lab"]),
 au("12-ansible-vault-and-secrets-management.md",["External secret managers","SSH keys, sudo and BMC","CI/CD integration","Rotation and incident","Lab"])]),
("iac/02-terraform.md","ph-iac-02","Terraform","2. Terraform",2,"Terraform workflow, state and backends, modules, loops and lifecycle, secrets, and production structure.",[
 au("18-terraform-refresher-why-providers-resources-and-the-workflow.md",["Five IaC Categories","Terraform OSS, HCP","Lab"]),
 au("19-terraform-state-in-depth-backends-locking-and-drift.md",["Azure Blob","HCP Terraform / Terraform Enterprise","Others","Migrating and restructuring","State in CI/CD","Lab"]),
 au("20-terraform-modules-and-reusable-infrastructure.md",["Worked example: network","Operating a module ecosystem","Sources, versions and distribution","Lab"]),
 au("21-terraform-loops-conditionals-lifecycle-and-gotchas.md",["Worked example: GPU capacity","String Directives","Lab"]),
 au("22-terraform-secrets-and-multiple-providers.md",["Typical multi-provider patterns","Secret Management Taxonomy","Provider versioning, locking","Putting it together","Lab"]),
 au("23-production-grade-terraform-structure-testing-and-team-workflows.md",["Keeping `live/` DRY","Guardrails: cost","Operating the estate","Terraform and GPU capacity","Lab"])]),
("observability/01-metrics-logs-traces-and-alerting.md","ph-obs-01","Metrics, logs, traces, SLOs and alerting","1. Observability and alerting",1,"The three pillars, Prometheus and PromQL, logging and tracing, SLOs, alerting and health checks.",[
 op("01-observability-foundations-metrics-logs-and-traces.md",["Observability for AI workloads","Operating the observability stack on GKE"]),
 op("02-prometheus-and-grafana.md",["PromQL for AI workloads","Operating Prometheus and Grafana on GKE"]),
 op("03-logging-with-loki-and-tracing-with-opentelemetry.md",["Operating Loki and OpenTelemetry on GKE"]),
 op("06-alerting-slos-and-health-checks-for-gpu-clusters.md",["Operating the alerting and SLO stack on GKE"])]),
("observability/02-reliability-incidents-and-on-call.md","ph-obs-02","Reliability, incidents, failure modes and on-call","2. Reliability and on-call",2,"Error budgets, incident response, post-mortems, failure modes, performance method, runbooks and on-call.",[
 op("13-reliability-engineering-for-ai-infrastructure.md",["Operating reliability engineering on GKE"]),
 op("11-incident-response-and-game-days.md",["Operating the incident response process"]),
 op("15-on-call-runbooks.md",["Operating the on-call process on GKE"]),
 op("07-failure-modes-and-detection.md",["GPU hardware failures","Model serving failures","Container image failures","Scheduler failures","Operating the failure mode catalogue"]),
 op("08-performance-engineering-methodology-and-decision-trees.md",["The roofline model","Operating the performance engineering stack","Capacity planning","The cost-vs-latency"])]),
]
spec=[{"out":o,"id":i,"title":t,"label":lb,"pos":pos,"desc":d,"chapters":c} for (o,i,t,lb,pos,d,c) in files]
json.dump(spec,open('spec_rest.json','w'),indent=1)
