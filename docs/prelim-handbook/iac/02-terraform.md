---
id: "ph-iac-02"
title: "Terraform"
sidebar_label: "2. Terraform"
sidebar_position: 2
description: "Terraform workflow, state and backends, modules, loops and lifecycle, secrets, and production structure."
---

# Terraform

## 4.18 Terraform refresher: why, providers, resources and the workflow

### 1. Declarative versus imperative

Suppose you run the same setup script on Monday and again on Friday. Because the script only knows how to perform steps, the second run either fails on the VPC that already exists or creates a duplicate subnet beside the first one. The script never asked what was already there. That gap is what a declarative tool closes.

An imperative script says how to build something, one step at a time: create a VPC, retry if it fails, create a subnet, attach it. Each step assumes the step before it went as planned. A declarative configuration says what should exist instead: a VPC with this CIDR, a subnet inside it, and three GPU instances. The tool compares the desired state with the actual state, then performs only the actions that are needed. Run it twice and the second run finds nothing to do, so it changes nothing. Run it after someone deletes one instance by hand and it creates exactly that one instance back.

The diagram shows the loop. The plan compares three things, the configuration, the state and the real world, and apply then changes the real world and the state. Each arrow in the diagram is a question. Configuration asks what you want. State asks what Terraform last created. The real world, reached through the provider's API, answers what is there now. Apply runs only after you have read the plan, and it updates both the real world and the state file so the next plan starts from the truth.

Idempotence is the first idea to hold onto. Idempotent means that doing the same thing twice gives the same result as doing it once. If you apply the same configuration twice, the second run reports no changes, and that silence is the signal that everything matches.

Drift is the second. Drift is the gap that opens when the real world stops matching the state and the configuration. Someone may have edited a resource by hand in the console during an incident, an autoscaler may have changed a node count, or the provider may have returned a value in a new format. The `plan` command detects drift by refreshing the real state, which asks the provider's API what each object looks like today. Drift that goes unnoticed becomes a surprise on the next apply, when Terraform tries to undo a change that someone made on purpose.

Terraform reads the references between resources to decide the order. If one resource uses `aws_subnet.x.id`, Terraform builds the subnet first, because the subnet's ID does not exist until the subnet does. Resources with no link between them are created in parallel, up to 10 at a time by default, and you can change that limit with `-parallelism`. This is why a large plan finishes faster than the same resources would in a script that runs them one after another.

A saved plan is the change you review and approve. The plan file records the exact actions Terraform computed. Applying that exact file guarantees there is no surprise between the review and the apply, because nothing gets recomputed. That is why 4.2 treats the saved plan as a review artefact, something a second person can read and approve before anything changes.

Many attribute changes force replacement. Replacement means the object is destroyed and created again, which is a real outage for anything that holds data or serves traffic. Terraform either destroys the object and then creates a new one, or creates the new one before destroying the old one, depending on how the resource is set up. The plan marks these with `-/+`. For stateful resources such as disks, databases and clusters, reading the plan closely for replacements is the core operational skill. A plan with one `-/+` on a database deserves a second look before anyone types `apply`.

Ansible and Terraform solve different problems. Terraform manages whether infrastructure objects exist and how they are configured, and it tracks them with state. Ansible configures what runs on the machines, once they exist (4.16). A common pattern is Terraform to create the GPU nodes, and Ansible to install the driver on them.

### 2. Architecture

Picture a plan that fails at 2 p.m. with a message about a timeout from an API you have never heard of. Terraform failures often come from one of its parts: a provider that cannot reach an API, or a state file that two people changed at once. To work out which part is involved, you need to know what each part does, because the error message names the part that noticed the problem, not always the part that caused it. The diagram shows how the pieces connect.

The core parses HCL, resolves variables, builds the resource graph, computes the differences between configuration, state and refreshed reality, and sequences the operations. It knows nothing about clouds. You can think of the core as the planner, the part that decides what must happen and in what order, while everything cloud-specific is handled elsewhere.

Providers do the cloud-specific work. Each provider is a plugin, a separate program that speaks a defined protocol with the core over gRPC (a remote-call protocol). It implements the resource types and data sources for one platform. Providers are versioned independently, so upgrading the Google provider does not force an upgrade of the Kubernetes provider. When you run `terraform init`, the providers download into `.terraform/providers`, and the exact versions and checksums are recorded in `.terraform.lock.hcl`. A checksum is a fingerprint of the file, so the lock file proves that the provider you tested is the one your teammate downloads. Commit that file to Git.

State lives in `terraform.tfstate`, a JSON file. It maps each resource address in your configuration to a real object ID, such as the ID of a particular GPU VM. It stores attributes, including sensitive values, in plaintext. Treat it as a secret, and store it remotely with locking (4.19). Locking means only one apply can change the state at a time, so two engineers cannot overwrite each other's work.

Backends decide where state lives and where operations run. The options include local storage, S3 with DynamoDB or a lockfile, GCS, Azure Blob, Terraform Cloud or HCP, Consul, PostgreSQL and a Kubernetes secret. A local file is fine for a lab. A team needs a shared backend with locking, because a laptop-only state file is one lost disk away from an orphaned cluster.

Registries and modules package reusable configuration with versions (4.20). A module is a folder of `.tf` files that you call like a function, with inputs and outputs. Workspaces let one configuration hold several state instances, as section 7 explains.

OpenTofu is the Linux Foundation fork, created after HashiCorp changed Terraform's licence to BUSL. A fork is a copy of the project that continues on its own path. The CLI and HCL are largely compatible, and you run OpenTofu with the `tofu` command. The two tools are diverging over time. OpenTofu offers state encryption, for example. Choose by licence, support and feature needs. Both tools read the same configuration for the common subset, so a team can start on one and move later with fewer surprises than you might expect.

### 3. HCL language essentials

#### Files and blocks

Terraform reads every `*.tf` file in a directory as one configuration, called the root module. The root module is the entry point, the folder you run commands in. It merges the files in lexical order, which means alphabetical order by filename. The filenames do not change how Terraform reads them, so a resource can sit in any file and still work. Conventions help people find things, though. You will usually see `main.tf` for the main resources, `variables.tf`, `outputs.tf`, `providers.tf` or `versions.tf`, `locals.tf` and `data.tf`. A new engineer who knows the convention can find a variable in seconds instead of searching the whole folder.

The next block pins the Terraform version and the providers, then configures the Google provider. The `terraform` block is where you state what the code needs, and the `provider` block is where you tell that provider which project and region to use.

```hcl
terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 5.30" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
```

Version constraints use the operators `=`, `!=`, `>`, `>=`, `<`, `<=` and `~>`. The pessimistic operator `~>` needs a closer look, because it is the one you will write most. It reads as "at least this, but do not cross the next significant digit." So `~> 5.30` allows `>= 5.30, < 6.0`, which lets minor updates in and blocks a major jump. `~> 5.30.1` allows `>= 5.30.1, < 5.31`, which is tighter, because the last digit is the one that moves. Pin providers with a range, and let the lock file hold the exact version. The range says what you are willing to accept, and the lock file records what you actually got. When you want a newer version, upgrade deliberately with `terraform init -upgrade`, and review the diff in the lock file before you commit it.

#### Variables, locals, outputs

Variables are the inputs to a configuration, locals are named values you reuse inside it, and outputs are the values you hand to other tools. Think of a configuration as a function. Variables are its arguments, locals are its intermediate calculations, and outputs are its return values. The following file shows all three, and it is the kind of file you will write for every GPU cluster.

```hcl
variable "gpu_node_count" {
  type        = number
  description = "Number of GPU worker nodes"
  default     = 2
  validation {
    condition     = var.gpu_node_count >= 1 && var.gpu_node_count <= 64
    error_message = "gpu_node_count must be between 1 and 64."
  }
}

variable "labels" {
  type    = map(string)
  default = { owner = "ml-platform", env = "lab" }
}

variable "node_pools" {
  type = map(object({
    machine_type = string
    gpu_type     = optional(string)
    gpu_count    = optional(number, 0)
    min_nodes    = number
    max_nodes    = number
  }))
}

variable "db_password" {
  type      = string
  sensitive = true                 # redacted in plan/apply output (still stored in state!)
}

locals {
  name_prefix = "${var.env}-${var.cluster}"
  common_labels = merge(var.labels, { managed_by = "terraform", cluster = var.cluster })
  total_max_gpus = sum([for p in values(var.node_pools) : p.max_nodes * p.gpu_count])
}

output "cluster_endpoint" {
  value       = google_container_cluster.main.endpoint
  description = "API server endpoint"
}
output "kubeconfig_cmd" {
  value = "gcloud container clusters get-credentials ${google_container_cluster.main.name} --region ${var.region}"
}
output "admin_password" {
  value     = random_password.admin.result
  sensitive = true
}
```

The validation block rejects a bad `gpu_node_count` before any API call happens. Picture someone typing a count far larger than the quota allows into the variable on a Friday evening. Without the check, Terraform would send create requests for every node, and the quota errors would arrive one by one. With the check, the mistake stops at `plan`, with the message you wrote. The `sensitive` flag hides `db_password` in plan and apply output, so it does not appear in a CI log, but the value is still stored in state. That is the trap to remember. Hiding a value from the screen does not hide it from the state file. The primitive types are `string`, `number` and `bool`. The collection types are `list(T)`, `set(T)` and `map(T)`. The structural types are `object({...})` and `tuple([...])`, and `any` accepts anything. Type constraints with `optional()` defaults make a module's interface readable without a separate document, because the type itself tells a caller which fields are required.

When the same variable is set in more than one place, the last source wins. That sounds simple, and it causes real confusion when someone forgets an old file. From lowest to highest, the order is the variable's `default`, the environment variable `TF_VAR_name`, `terraform.tfvars`, `terraform.tfvars.json`, the `*.auto.tfvars` files in alphabetical order, and finally `-var` and `-var-file` on the command line, in the order you give them. If a plan shows a node count you did not expect, check the sources from the bottom of this list upward. The `validation`, `precondition`, `postcondition` and `check` blocks add guardrails on top of this, so a bad value fails early.

#### Resources and data sources

Resources are where the infrastructure actually comes from. The next block builds a small network and a GPU instance. The references between the blocks decide the order in which Terraform creates them, so you rarely need to write the order yourself. Read the blocks as a story. The data source finds the image, the network is created, the subnet lives inside it, and each GPU instance attaches to that subnet.

```hcl
data "google_compute_image" "ubuntu" {
  family  = "ubuntu-2204-lts"
  project = "ubuntu-os-cloud"
}

resource "google_compute_network" "fabric" {
  name                    = "${local.name_prefix}-vpc"
  auto_create_subnetworks = false
  mtu                     = 8896                         # jumbo frames within the VPC
}

resource "google_compute_subnetwork" "compute" {
  name          = "${local.name_prefix}-compute"
  ip_cidr_range = "10.10.0.0/20"
  region        = var.region
  network       = google_compute_network.fabric.id       # implicit dependency edge
}

resource "google_compute_instance" "gpu" {
  count        = var.gpu_node_count
  name         = "${local.name_prefix}-gpu-${count.index}"
  machine_type = "a2-highgpu-1g"
  zone         = var.zone
  boot_disk {
    initialize_params {
      image = data.google_compute_image.ubuntu.self_link
      size  = 200
    }
  }
  guest_accelerator {
    type  = "nvidia-tesla-a100"
    count = 1
  }
  scheduling {
    on_host_maintenance = "TERMINATE"                    # required for GPU instances
  }
  network_interface {
    subnetwork = google_compute_subnetwork.compute.id
  }
  labels = local.common_labels
}
```

A resource block, written `resource "TYPE" "NAME"`, creates and manages one object. The type says what kind of thing it is, and the name is your local label for it. Together they form the address `TYPE.NAME`, with `[index]` or `["key"]` added for repeated resources, so `google_compute_instance.gpu[1]` means the second GPU VM. When one resource refers to an attribute of another, Terraform creates an implicit dependency. That is the reference doing its job, and it is the normal way to order things. Use `depends_on` only when a dependency is hidden from the configuration, for example when a resource needs an IAM role that it never references by name.

A data source, written `data "TYPE" "NAME"`, reads existing information without managing it. Examples include the latest image, an existing VPC, the caller identity and the available zones. A data source is a read-only question to the provider. Terraform reads data sources during the plan. If their arguments depend on values that are not known yet, the read waits until apply, and the plan shows the value as known after apply.

Expressions include references, string interpolation such as `"${...}"`, conditionals such as `cond ? a : b`, `for` expressions such as `[for x in list : upper(x)]` and `{for k, v in map : k => v.name}`, splat expressions such as `aws_instance.web[*].id`, and the functions `try()`, `coalesce()` and `lookup()`. A splat collects one attribute from every element of a list in a single expression. The built-in functions cover strings, numbers, collections (`merge`, `flatten`, `zipmap`, `setproduct`, `cidrsubnet`, `cidrhost`), files (`file`, `templatefile`), encoding (`jsonencode`, `yamlencode`, `base64encode`), hashing and crypto, and dates and times. The `cidrsubnet` function is worth knowing early, because it carves subnets out of a larger range without manual arithmetic. Terraform has no user-defined functions, so you use locals and modules for that job.

Meta-arguments are `count`, `for_each`, `depends_on`, `provider` and `lifecycle`. They change how Terraform treats a resource, rather than what the resource is, and 4.21 covers them in depth.

Dynamic blocks generate repeated nested blocks from a collection. Without them, a firewall with six protocols needs six nearly identical blocks, and a seventh protocol means editing the code in two places. The next block creates an allow rule for each protocol without writing each rule by hand.

```hcl
resource "google_compute_firewall" "internal" {
  name    = "${local.name_prefix}-allow-internal"
  network = google_compute_network.fabric.name
  dynamic "allow" {
    for_each = { tcp = ["0-65535"], udp = ["0-65535"], icmp = [] }
    content {
      protocol = allow.key
      ports    = allow.value
    }
  }
  source_ranges = ["10.10.0.0/16"]
}
```

Provisioners such as `local-exec` and `remote-exec` are a last resort. A provisioner runs a command on a machine or on the local laptop as part of apply, and it sits outside the plan, so Terraform cannot predict its effects. Prefer user-data or cloud-init, which run once at first boot and are part of the instance definition, pre-built images or Ansible (4.2, 4.17). The `terraform_data` and `null_resource` resources can trigger external actions when something changes, and they are the usual way to rerun a command when an input changes.

Sensitive values need care. `sensitive = true` hides an output from display, but the state still holds the value. Ephemeral values and resources, in newer Terraform and OpenTofu versions, can keep some secrets out of state (4.22). Until you use those, assume any secret in your configuration ends up in the state file, and protect the state file accordingly.

The walkthrough in *Terraform: Up and Running*, chapter 2 (*Getting Started with Terraform*), shows how these pieces fit together. Brikman builds the example in three steps, and each step adds one idea. The three steps are useful to follow because they match how a real stack grows, from one server to a scaled group to a front door.

Step one is a single server with a security group. A security group is a cloud firewall attached to an instance. The `aws_instance.example` resource has a `user_data` heredoc, `user_data = <<-EOF ... busybox httpd -f -p ${var.server_port} & EOF`, and it sets `user_data_replace_on_change = true`. A heredoc is a multi-line string, and `user_data` is the script the instance runs on first boot. The setting `user_data_replace_on_change` means that a changed script replaces the server, rather than quietly changing a file on a running machine. The instance also references `vpc_security_group_ids = [aws_security_group.instance.id]`. That reference creates an implicit dependency, which you can see in the output of `terraform graph`: `[root] aws_instance.example -> [root] aws_security_group.instance`. Read the arrow as "needs", so the instance cannot be built until its security group exists.

Step two is an Auto Scaling Group, which keeps a set of identical servers running. An `aws_launch_configuration` is immutable, so any change to its `image_id` or `user_data` forces a replacement, shown as `-/+`. The catch is that `aws_autoscaling_group.example` points at `aws_launch_configuration.example.name`. AWS refuses to delete the old launch configuration while the group still uses it, so a plain replacement fails halfway through. Adding `lifecycle { create_before_destroy = true }` flips the order to `+/-`. Terraform creates the new launch configuration first, points the group at it, and only then deletes the old one. The model of this ordering is in `code/part04/terraform_workflow_dag.py`, which lets you see the same sequence without a cloud account.

Step three adds the load balancer, which is the front door that spreads traffic across the servers. The example reads the existing network with `data "aws_vpc" "default" { default = true }` and `data "aws_subnets" "default"`, so it reuses the default network instead of creating one. Then it defines `aws_lb` with `load_balancer_type = "application"`, an `aws_lb_listener` on port `80` with a default `fixed-response` of `404`, an `aws_lb_target_group` with a `health_check`, and an `aws_lb_listener_rule` with `path_pattern = ["*"]` that forwards to the group's `target_group_arns`. The listener's default answer is a 404, so a request that matches no rule gets a clear "not found" from the load balancer instead of reaching a server that does not know the path. Together they route traffic across the healthy instances and export `output "alb_dns_name"`, so you can read the address from the outputs after apply.

When a dependent resource still points at the object you are replacing, add `lifecycle { create_before_destroy = true }` so the new object exists before the old one goes away. Without it, the destroy step runs first, and the dependent resource is left pointing at nothing for the length of the gap.

### 4. The workflow and CLI reference

Most Terraform work follows one loop: write the code, check it, plan it, review the plan, apply the saved plan, and then read the outputs. Picture a Tuesday change to add two GPU nodes. You edit the count, format the file, validate the syntax, save a plan, read it, and only then apply exactly that plan. The diagram shows that loop, and the command block after it lists the commands you will use most, with a short note on when each one earns its place.

```bash
terraform version                              # CLI + provider versions
terraform init                                 # download providers/modules, configure backend, write .terraform.lock.hcl
terraform init -upgrade                        # move to the newest versions allowed by constraints
terraform init -reconfigure                    # change backend config without migrating state
terraform init -migrate-state                  # move state to a new backend (prompts)
terraform fmt -recursive -check                # CI formatting check (exit 3 if unformatted); drop -check to rewrite
terraform validate                             # syntax, types, references (no API calls)
terraform plan -out=tfplan -var-file=envs/lab.tfvars       # compute the diff and save the plan
terraform plan -refresh-only                   # show drift only (updates state if you then apply)
terraform plan -replace=google_compute_instance.gpu[1]     # force recreation of one resource (replaces `taint`)
terraform plan -target=module.net              # emergency only; leaves partial drift
terraform show tfplan                          # human-readable saved plan
terraform show -json tfplan > plan.json        # machine-readable plan for policy checks (4.2)
terraform apply tfplan                         # apply exactly the reviewed plan (no prompt)
terraform apply -auto-approve                  # CI only, after a saved plan was reviewed
terraform destroy                              # delete everything in this state (plan first: `plan -destroy`)
terraform output -json                         # outputs as JSON (feeds Ansible/CI)
terraform state list                           # resources in state
terraform state show google_compute_instance.gpu[0]
terraform state mv A B                         # rename an address without recreating
terraform state rm ADDR                        # forget a resource without deleting it
terraform import ADDR ID                       # adopt an existing object (or use import blocks, below)
terraform console                              # REPL for expressions
terraform graph | dot -Tsvg > graph.svg        # DAG visualisation
terraform providers                            # providers required, by module
terraform force-unlock LOCK_ID                 # break a stuck lock (confirm nobody is running)
terraform taint / untaint                      # legacy; use -replace
TF_LOG=DEBUG TF_LOG_PATH=tf.log terraform plan # debug logging (may contain secrets)
```

Read the commands in the order of the loop. The plan output is the part to read slowly, because it tells you what will be created, changed or destroyed. Most of the damage Terraform does to a team starts with a plan that someone skimmed.

A few symbols carry most of the meaning. `+` means create, `~` means update in place, and `-` means destroy. `-/+` means destroy and then create, while `+/-` means create before destroy. `<=` marks a data read. The phrase "known after apply" marks a value Terraform cannot know until apply runs, because it depends on something the cloud creates, such as an IP address. "forces replacement" names the attribute that caused a replacement, which tells you what to change if you want to avoid it. Always read the summary line, which reads "Plan: X to add, Y to change, Z to destroy". Then look for unexpected destroys and replacements, especially of stateful objects. A summary with "0 to destroy" that you did not expect is good news, and a summary with a destroy you did not expect is the moment to stop.

A handful of environment variables change how Terraform behaves. `TF_VAR_*` sets variables from the shell, which is handy in CI. `TF_CLI_ARGS_plan` adds flags to every plan. `TF_IN_AUTOMATION=1` and `TF_INPUT=0` keep CI runs from prompting, because a prompt in a pipeline just hangs until a timeout. `TF_PLUGIN_CACHE_DIR` shares provider downloads across projects, so you do not fetch the same provider many times. `TF_DATA_DIR` and `TF_WORKSPACE` set the data directory and the workspace. Your CLI settings live in `~/.terraformrc`, which holds provider mirrors and credentials.

#### Targeted and partial runs

`-target` is an escape hatch. Use it for recovery and for breaking cycles, when a single object must be fixed before the rest of the plan can be read. Routine use leaves the configuration and the state out of step, and it hides dependencies, because the resources you did not target keep their old state. On large estates, split state by blast radius (4.23) instead of targeting resources one at a time. Blast radius is how much breaks if one apply goes wrong, and smaller states keep that radius small.

### 5. Drift, import and refactoring

Infrastructure changes when nobody is watching. Sometimes an engineer clicks a setting in the console during an incident, and sometimes an autoscaler changes a count. Those changes are real, and they are invisible to your code until something compares the two. The three tasks in this section are how you find those changes, bring existing objects under Terraform, and reorganise code without destroying anything.

#### Detecting and handling drift

`terraform plan` refreshes by default, which means it asks the provider for the current state of each object before it compares. With `-refresh-only`, you accept the real-world changes into state without changing the infrastructure. Without it, the plan shows the changes needed to revert reality to match the configuration. Decide each drift on its merits, because the right answer depends on why the change happened. You can revert it with an apply, if the change was a mistake. You can codify it by editing the configuration to match, if the change was the new intent. Or you can ignore an attribute that changes legitimately outside Terraform with `lifecycle { ignore_changes = [...] }` (4.21), such as a node count that an autoscaler owns. Schedule a nightly plan (4.2), so drift shows up as a report rather than a surprise during the next change.

#### Importing existing infrastructure

Infrastructure created by hand can come under management without being recreated. Recreating a production bucket to fix its management is the kind of fix that deletes the data. The import block below tells Terraform which existing bucket to adopt, so the object stays where it is and only the record of it changes.

```hcl
# imports.tf (Terraform 1.5+)
import {
  to = google_storage_bucket.checkpoints
  id = "my-project/ml-checkpoints-prod"
}
```

Then run the generate-and-plan sequence.

```bash
terraform plan -generate-config-out=generated.tf     # draft HCL from the real resource; review and edit it
terraform plan                                        # shows "1 to import"
terraform apply                                       # records it in state
```

Always follow an import with a clean `plan` that reports "No changes". That result proves the configuration matches reality. If the plan still shows changes, the code and the real object disagree, and an apply would push the disagreement onto the real bucket. Imported resources often need extra arguments before the plan is clean, such as a label that the console added or a retention setting you never wrote down. `terraform import` on the CLI does the same job one resource at a time, without generating any code, which is useful for a single object. Tools such as terraformer and cloud-specific exporters help with bulk discovery, but their output is messy and needs refactoring before you rely on it.

#### Refactoring safely

Renaming a resource, or moving it into a module, looks to Terraform like one resource being removed and another being added. The state entry for the old name has no matching configuration, and the new name has no state entry, so the plan destroys and recreates the object. For a network or a database, that is a serious outage. Declare the move instead, so Terraform knows the object is the same object under a new name.

```hcl
moved {
  from = google_compute_network.fabric
  to   = module.network.google_compute_network.this
}
removed {                                 # Terraform 1.7+: stop managing without destroying
  from = google_compute_instance.legacy
  lifecycle { destroy = false }
}
```

A `moved` block is reviewed code. Manual `terraform state mv` is state surgery that nobody reviews, whereas a `moved` block travels through CI with the rest of a module upgrade or rename. Anyone reading the pull request can see the rename, and the plan proves it works. In the plan, look for "has moved" rather than a destroy and create pair. If you see the pair instead, the move block does not match the address, and you should stop before applying.

#### State commands (use with care)

The commands `state list`, `state show`, `state mv`, `state rm`, `state pull` and `state push` work directly on state. `pull` downloads raw state so you can inspect it. `push` overwrites remote state, and it can destroy someone's work. Think of state as the ledger, and push as writing a new page over it. Terraform refuses on a lineage or serial mismatch unless you force it, and the refusal is a warning that someone else changed the state since you read it. Prefer `moved`, `import` and `removed` blocks over hand-edited state, because the blocks leave a reviewable trail. Back up state before any surgery, and make sure nobody else is applying, which the locks help you confirm.

### 6. Providers and authentication

Before a plan can reach a cloud, a provider has to be declared and given credentials. Without both, the plan fails at its first API call, usually with an authentication error that looks unrelated to the code you changed.

Declare providers in `required_providers`, and configure them in `provider` blocks. If you need more than one configuration of the same provider, for example one per region, use `alias` (4.22).

Authenticate without static keys. A static key is a long-lived secret copied into a file, and it stays valid long after the person who made it has left. You can use credentials provided by the environment, workload identity, instance profiles, or OIDC from CI (4.2). Each of these issues short-lived credentials on demand. Never put keys in `.tf` files, or in `.tfvars` files committed to Git, because Git keeps the history even after you delete the file.

GPU cloud providers cover a wide range. The major clouds are `hashicorp/google`, `aws` and `azurerm`. Nebius comes through the `nebius/nebius` provider, and CoreWeave offers both a Kubernetes-native and an API provider. Oracle OCI and Lambda have providers too, and bare-metal tooling includes MAAS, Ironic through OpenStack, and Redfish providers for BMCs. See 4.24 and Part 7 for the details.

The Kubernetes and Helm providers (4.25) manage objects inside a cluster. Avoid creating the cluster and deploying into it in one configuration. The providers need cluster credentials at plan time, and a cluster that does not exist yet has no credentials to give. Split the work into layers, with the cluster in one state and the workloads in another.

For air-gapped or rate-limited environments, use provider mirrors or caches, and verify checksums through the lock file. A mirror is a local copy of the providers, so a build can finish when the public registry is slow or unreachable.

### 7. Workspaces and environments

Staging and production often share code, so their state has to stay apart. Otherwise a change tested in staging can reach production with the same command, and nobody notices which target was active.

A workspace is a named copy of state for the same configuration. Create one with `terraform workspace new staging`, switch to it with `workspace select`, list them with `workspace list`, and read the current name inside configuration as `terraform.workspace`. Workspaces are a convenience, not isolation. Every workspace shares the same code, backend configuration and credentials. An apply run in the wrong workspace therefore hits the wrong environment, and the only guard is the name in your prompt. That is a weak guard for production.

Many teams prefer a directory for each environment. Each root module, such as `envs/prod` and `envs/staging`, has its own backend and credentials, while the shared modules stay common. The folder name is visible in every path you type, so a wrong target is harder to hit by accident. That layout makes production safer and reviews clearer (4.23). Workspaces suit temporary copies, such as benchmark clusters or per-branch preview environments that you destroy when the work is done.

### 9. A small end-to-end example

The example below uses only local providers, so you can try it on any machine without a cloud account. It creates a random cluster name and renders an inventory file from a list of nodes. Nothing in it costs money, and every idea from the chapter appears in a small form: variables, a resource with a generated value, a template, an output, and the plan-apply loop.

```hcl
# main.tf: local-only providers, safe to try anywhere
terraform {
  required_providers {
    random = { source = "hashicorp/random", version = "~> 3.6" }
    local  = { source = "hashicorp/local",  version = "~> 2.5" }
  }
}

variable "nodes" {
  type    = map(object({ gpus = number }))
  default = { gpu01 = { gpus = 8 }, gpu02 = { gpus = 8 }, gpu03 = { gpus = 4 } }
}

resource "random_pet" "cluster" { length = 2 }

resource "local_file" "inventory" {
  filename = "${path.module}/inventory.ini"
  content = templatefile("${path.module}/inventory.tftpl", {
    cluster = random_pet.cluster.id
    nodes   = var.nodes
  })
}

output "inventory_path" { value = local_file.inventory.filename }
```

The template file fills in the cluster name and one line for each node.

```text
# inventory.tftpl
# cluster: ${cluster}
[gpu]
%{ for name, n in nodes ~}
${name} gpus=${n.gpus}
%{ endfor ~}
```

Run the first three commands, then check the result. The first run creates the files, and it also creates the random cluster name, which is saved in state. The second plan should report "No changes", which shows the configuration is idempotent. Then add `gpu04` to `var.nodes`. The plan changes only the file, because the cluster name is already recorded in state and `random_pet` stays untouched. If the cluster name changed on that run, the random resource would have been recreated, and you would have caught a bug in the code that generates it.

```bash
terraform init && terraform plan -out=tfplan && terraform apply tfplan
terraform plan                           # "No changes": idempotent
# edit var.nodes to add gpu04, plan: only the file changes, random_pet is untouched
terraform state list; terraform output
terraform destroy
```

This pattern, where Terraform output is rendered as an Ansible inventory, is the simplest bridge between provisioning and configuration (4.27). Terraform decides which machines exist and what they are called, and Ansible decides what runs on them. The rendered file is the handoff between the two.

### 11. Common mistakes

The mistakes below look harmless when you make them, and they cost you later. Check your own configurations and reviews against this list.

- Applying without a reviewed plan, or ignoring the replacements in a plan.
- Editing state by hand, or using `-target` as a habit.
- Committing `.tfstate` files, `.tfvars` files that hold secrets, or crash logs, and not committing `.terraform.lock.hcl`.
- Leaving providers or Terraform versions unpinned, which causes surprise upgrades in CI.
- Hard-coding IDs, regions or AMIs instead of using variables and data sources.
- Keeping one giant root module and one state for everything, which means a huge blast radius and slow plans.
- Using workspaces as the main isolation boundary for production.
- Using provisioners to configure machines when images or Ansible would do the job better.
- Copying resources instead of using `for_each` or modules, or using `count` where keys are needed. When an index shifts, the resources it points to are destroyed.
- Leaving the `destroy` and `import` paths unpracticed until an incident forces you to use them.

### 12. Interview angles

These questions test the ideas in this chapter. Try to answer each one in your own words before you read further.

- "What is Terraform state and why is it needed? What can go wrong with it?"
- "Explain `plan` and `apply`; what does `-out` give you?"
- "How does Terraform decide ordering? What is `depends_on` for?"
- "A plan shows `-/+` on a database. What do you do?"
- "How do you bring existing infrastructure under Terraform?" (Import blocks, plan clean.)
- "How do you rename or move resources without recreating them?" (`moved`.)
- "Terraform vs OpenTofu vs Pulumi vs Crossplane vs Ansible for provisioning?"
- "Workspaces vs directories for environments?"
- "How do you handle drift?"

### Checkpoint questions (20)

<details>
<summary>1. In *Terraform: Up and Running* Chapter 1, what are the five categories of Infrastructure-as-Code tools, and how do they fit together in an AI platform?</summary>

1. Ad-hoc scripts, written in Bash or Python, handle one-off operational glue and custom checks.
2. Server templating tools such as Packer and Docker bake immutable VM golden images, with NVIDIA drivers and OFED pre-installed, and container images.
3. Provisioning tools such as Terraform, OpenTofu, CloudFormation and Pulumi build the cloud or datacenter foundation: VPCs, subnets, firewall rules, storage buckets, IAM, GKE or EKS clusters, and GPU VMs booted from Packer images.
4. Configuration management tools such as Ansible handle day-2 host configuration, Slurm and fabric tuning, and rolling maintenance on running servers.
5. Orchestration tools such as Kubernetes and Slurm schedule, monitor, heal and autoscale distributed training and inference workloads across the fleet.
</details>

<details>
<summary>2. How does Brikman's `count = 10 -> 15 -> 5` example (*Terraform: Up and Running* Chapter 1) illustrate the difference between procedural configuration management and declarative stateful provisioning?</summary>

Suppose you deploy 10 EC2 instances (`count: 10`) and then change the number to `15`.
- Procedural and stateless: re-running a naive `count: 15` task launches 15 instances again, leaving 25 instances running unless you add tag-based `exact_count` filters by hand. If you later reduce `count` to `5`, a stateless tool does not know which 10 to terminate.
- Declarative and stateful, with Terraform: `terraform.tfstate` records the exact IDs of the 10 existing instances. Changing `count = 10` to `15` computes a diff of `+5 to add`, and changing `15` to `5` computes `-10 to destroy` automatically.
</details>

<details>
<summary>3. How do Terraform Core and Provider plugins divide responsibilities, and why must `.terraform.lock.hcl` be committed to Git?</summary>

- Terraform Core, the CLI binary, parses HCL files, evaluates expressions, builds the resource dependency DAG, diffs configuration against state, and runs the graph in parallel (`-parallelism=10`). Core contains zero cloud-specific code.
- Provider plugins, such as `hashicorp/google`, `hashicorp/aws` and `nebius/nebius`, are separate Go binaries. `terraform init` downloads them into `.terraform/providers/`. They talk to Core over local gRPC and translate create, read, update and delete operations into cloud REST API calls.
- `.terraform.lock.hcl` records the exact resolved provider version and the SHA-256 hashes (`h1:`, `zh:`) for each platform. Committing it to Git means every engineer and CI runner installs the same verified provider binary.
</details>

<details>
<summary>4. What is the difference between the pessimistic version constraints `~> 5.30` and `~> 5.30.1`, and how do you upgrade providers intentionally?</summary>

The pessimistic operator `~>` lets only the rightmost component you specify move.
- `~> 5.30` allows any 5.x release from `>= 5.30.0` up to, but not including, `6.0.0`. For example, 5.42.0 is allowed and 6.0.0 is blocked.
- `~> 5.30.1` allows only patch releases from `>= 5.30.1` up to, but not including, `5.31.0`. For example, 5.30.9 is allowed and 5.31.0 is blocked.

A normal `terraform init` obeys `.terraform.lock.hcl`. To upgrade on purpose, run `terraform init -upgrade` within your `~>` bounds, which updates the lock file, and review the `.terraform.lock.hcl` diff in a pull request.
</details>

<details>
<summary>5. What is the exact precedence order for Terraform Input Variables from lowest to highest?</summary>

From lowest to highest precedence, where each later source overrides the earlier ones:
1. The `default` value in the `variable "..." {}` block.
2. `TF_VAR_<name>` environment variables.
3. The `terraform.tfvars` file, if present.
4. The `terraform.tfvars.json` file, if present.
5. Any `*.auto.tfvars` or `*.auto.tfvars.json` files, processed in lexical filename order.
6. Command-line `-var="k=v"` and `-var-file="envs/prod.tfvars"` flags, taken in the order they appear. The last flag wins.
</details>

<details>
<summary>6. What does `sensitive = true` on a variable or output actually protect, and what does it NOT protect?</summary>

Setting `sensitive = true` on a `variable` or `output` redacts its value as `(sensitive value)` in terminal output during `terraform plan`, `terraform apply` and `terraform output`. Sensitivity also spreads to any expression derived from that value. It does not protect the value anywhere else, though. Both `terraform.tfstate` and a saved `tfplan` file still hold the raw plaintext value. Remote state buckets and plan artifacts therefore need encryption and tight IAM. Terraform 1.10+ and OpenTofu's `ephemeral` variables and resources can keep transient tokens out of state.
</details>

<details>
<summary>7. How does Terraform build its Resource Dependency Graph (`DAG`), and when do you need `depends_on`?</summary>

When resource B refers to an attribute of resource A, Terraform adds an implicit dependency edge on its own. For example, `google_compute_subnetwork.compute` sets `network = google_compute_network.fabric.id`, so during `apply`, `fabric` is created before `compute`. During `destroy`, the order reverses. Unrelated resources run in parallel, up to `-parallelism=10`. You need an explicit `depends_on = [...]` only when a dependency is invisible in the HCL. One case is a VM whose startup script needs an IAM role binding (`google_project_iam_member`) or a NAT gateway route to be active before the VM boots, even though the VM block never references that binding.
</details>

<details>
<summary>8. Why do GPU instances on GCP require `scheduling { on_host_maintenance = "TERMINATE" }`?</summary>

Standard CPU VMs on Google Cloud default to `on_host_maintenance = "MIGRATE"`, which live-migrates them during host hardware maintenance. Physical NVIDIA GPUs, such as `nvidia-tesla-a100` or an H100 on `a3-highgpu-8g`, attach directly through PCIe or NVLink passthrough. They cannot be live-migrated across hypervisors. So GCP's API rejects GPU VM creation unless you set `on_host_maintenance = "TERMINATE"` explicitly.
</details>

<details>
<summary>9. Decode all six action symbols in `terraform plan` output (`+`, `~`, `-`, `-/+`, `+/-`, `<=`).</summary>

- `+` (create): the resource will be created.
- `~` (update in place): a mutable attribute, such as labels, tags or firewall rules, is updated through the cloud API without destroying the resource.
- `-` (destroy): the resource will be permanently deleted.
- `-/+` (destroy, then create): an immutable attribute changed, and the plan notes `# forces replacement`. Terraform destroys the existing resource first, then creates a new one.
- `+/-` (create, then destroy): this appears when `lifecycle { create_before_destroy = true }` is set. Terraform creates the replacement first, updates the dependents, and destroys the old resource last.
- `<=` (read): a data source whose inputs depend on values known only at apply time is read during the apply phase.
</details>

<details>
<summary>10. In *Terraform: Up and Running* Chapter 2, why did replacing an `aws_launch_configuration` used by an `aws_autoscaling_group` fail until `create_before_destroy = true` was added?</summary>

An `aws_launch_configuration` is immutable. Changing its `image_id` or `user_data` forces a `-/+` replacement. With the default order, destroy comes first, so Terraform tries to delete the old launch configuration before it updates the `aws_autoscaling_group`. AWS rejects that call, because an active group still references the old configuration. Adding `lifecycle { create_before_destroy = true }` to the launch configuration and the group changes the order. Terraform creates the new launch configuration first (`+/-`), repoints the group to it, and then deletes the old one cleanly.
</details>

<details>
<summary>11. Compare `terraform fmt -check`, `terraform validate`, and `terraform plan` in a CI pipeline.</summary>

- `terraform fmt -recursive -check` checks canonical HCL formatting in milliseconds, without provider plugins. It exits with `3` if any `.tf` file is unformatted.
- `terraform validate` runs after `terraform init -backend=false`. It checks HCL syntax, attribute names against provider schemas, variable types and internal references, all offline. It makes no cloud API calls and does not read state.
- `terraform plan -out=tfplan`, run with `TF_INPUT=0` or `-input=false`, authenticates to the backend and cloud APIs, locks state, refreshes live resources, evaluates data sources and computes the exact execution plan.
</details>

<details>
<summary>12. How do you force Terraform to recreate a single unhealthy VM without using the deprecated `terraform taint` command?</summary>

Pass `-replace=<resource_address>` to `terraform plan` or `apply`, for example `terraform plan -replace="google_compute_instance.gpu[1]" -out=tfplan`. The old `terraform taint` command changed the remote state file right away, before anyone reviewed a plan, which could affect concurrent runs. `-replace` is part of the plan itself, so you review it together with everything else in `tfplan`.
</details>

<details>
<summary>13. What is the difference between normal `terraform plan` and `terraform plan -refresh-only` when investigating drift?</summary>

- A normal `terraform plan` refreshes state from the cloud APIs, then proposes actions (`~`, `-/+`, `+`, `-`) that overwrite real-world drift so reality matches your `.tf` code.
- `terraform plan -refresh-only` compares the current `terraform.tfstate` with the live APIs and shows only what changed outside Terraform. It proposes no changes to cloud resources. If you apply a refresh-only plan, Terraform updates `terraform.tfstate` to match reality.
</details>

<details>
<summary>14. How do Declarative `import {}` blocks (Terraform 1.5+) and `-generate-config-out` improve on the legacy `terraform import` CLI command?</summary>

- The legacy `terraform import ADDR ID` command changes the remote state right away, with no review. You write the `.tf` block by hand first, and it imports one resource at a time.
- Declarative `import { to = ..., id = "..." }` blocks are committed and reviewed in Git like any other code. One plan and apply cycle can import dozens of resources. With `terraform plan -generate-config-out=generated.tf`, Terraform scaffolds the HCL resource block from the cloud API. Run `terraform plan` again until it reports `No changes` before you merge.
</details>

<details>
<summary>15. How do `moved {}` and `removed {}` blocks allow safe refactoring in CI without manual `terraform state mv/rm` surgery?</summary>

- A `moved` block, such as `moved { from = google_compute_network.fabric, to = module.network.google_compute_network.this }`, handles a rename or a move into a child module. Without it, Terraform sees the old address removed and the new one added, which means destroy and create. With the block, Terraform rebinds the existing state object to the new address during the plan. The plan reports `# google_compute_network.fabric has moved to module.network.google_compute_network.this`, and nothing is destroyed. A reviewer can check the change in a pull request.
- A `removed` block for `google_compute_instance.legacy` (Terraform 1.7+) sets `destroy=false`, so Terraform stops managing the resource without destroying it. It does what `terraform state rm` does, but as code. The real cloud object keeps running.
</details>

<details>
<summary>16. Why is routine use of `terraform plan -target=...` an anti-pattern, and what should you do instead?</summary>

`-target=module.net` tells Terraform to evaluate only part of the dependency DAG. Resources outside the target are ignored. That leaves your `.tf` code, `terraform.tfstate` and live infrastructure out of sync until you run a full, untargeted apply. Reserve `-target` for emergency recovery. If routine plans are too slow or risky, split the monolithic root module into smaller layered root modules, such as `network/`, `storage/`, `gke/` and `gpu-pools/`, as chapter 4.23 explains.
</details>

<details>
<summary>17. Why are `terraform workspace`s risky for separating `prod` and `staging`, and when ARE workspaces useful?</summary>

All CLI workspaces in one directory share the same backend storage bucket, the same cloud credentials and the same `.tf` files. An engineer who forgets which workspace the terminal points at, which `terraform workspace show` reveals, can apply a dev change to production. IAM permissions are also hard to restrict per workspace. For permanent environments, use separate directories, such as `envs/prod/` and `envs/staging/`, with separate state buckets and separate OIDC IAM roles. Use CLI workspaces only for short-lived feature or benchmark copies inside a dev account.
</details>

<details>
<summary>18. Why shouldn't you create a Kubernetes cluster (`google_container_cluster`) and deploy resources into it (`kubernetes_namespace`, `helm_release`) inside the same root module?</summary>

The `kubernetes` and `helm` providers open their API connections during the plan phase. If `google_container_cluster.main` does not exist yet, or is being replaced, its endpoint and CA certificate are `(known after apply)`. The providers then fail during the plan, or fall back to `localhost:8080`. A combined stack also races on destroy, because cluster deletion can happen while in-cluster finalizers are still running. Split the work into Layer 1 (cluster and node pools) and Layer 2 (platform Helm charts and GitOps bootstrap), each with its own root module (Chapter 4.25).
</details>

<details>
<summary>19. Compare Terraform OSS, HCP Terraform (Terraform Cloud/Enterprise), and OpenTofu.</summary>

- Terraform OSS CLI is HashiCorp's standard CLI, licensed under the Business Source License, BUSL 1.1, since v1.5.6. It has a ubiquitous provider ecosystem through `registry.terraform.io`.
- HCP Terraform and Terraform Enterprise are HashiCorp's managed control plane. They add remote execution runners, state storage, RBAC, Sentinel or OPA policy gates, a private module registry and continuous drift detection.
- OpenTofu, run with the `tofu` CLI, is the Linux Foundation's open-source drop-in fork of Terraform 1.6 and later, licensed under MPL 2.0. It adds native client-side state and plan encryption (AES-GCM through KMS or a passphrase), `for_each` on `provider` blocks, and early variable evaluation in `backend` and `module` source blocks.
</details>

<details>
<summary>20. How do `local_file` and `templatefile()` bridge Terraform provisioning with Ansible configuration management?</summary>

After Terraform provisions GPU VMs and networks, a `local_file` resource, or `terraform output -json`, renders `inventory.tftpl`. It calls `templatefile("${path.module}/inventory.tftpl", { cluster = ..., nodes = ... })` to produce a ready-to-use `inventory.ini` or `hosts.yml`. The file lists each provisioned node's private IP, rack or zone label and GPU count. Nobody has to copy IP addresses by hand between Terraform and Ansible.
</details>

## 4.19 Terraform state in depth: backends, locking and drift

### 1. What state is

Terraform keeps its memory in one JSON document, `terraform.tfstate`. Open that file and you can see what Terraform believes it manages, which is a useful exercise the first time you inherit a stack. The top level holds a `version`, a `lineage` (a unique id for this state's history), a `serial` (incremented on each write), the Terraform version, the outputs and a list of resources. The lineage tells Terraform that two state files come from the same history, and the serial tells it which version is newer. Each resource instance records its address, provider, attributes, dependencies and schema version. Its attributes include values the provider computed, such as IDs, IPs and ARNs. Those computed values are the reason state exists at all, because your code rarely contains them.

Here is a small example with one GPU instance.

```json
{
  "version": 4,
  "terraform_version": "1.8.5",
  "serial": 42,
  "lineage": "b2a4c5f0-....",
  "outputs": { "cluster_endpoint": { "value": "34.1.2.3", "type": "string" } },
  "resources": [
    { "mode": "managed", "type": "google_compute_instance", "name": "gpu",
      "provider": "provider[\"registry.terraform.io/hashicorp/google\"]",
      "instances": [ { "index_key": 0, "attributes": { "id": "projects/p/zones/z/instances/lab-gpu-0", "name": "lab-gpu-0", "...": "..." } } ] }
  ]
}
```

Notice the `id` attribute. You never typed it in your code. The cloud provider returned it, and Terraform saved it here. That is the link between the name in your code and the object in the cloud, and everything the plan does depends on that link being correct.

Terraform needs this file for four reasons. Each reason maps to a failure you will see if the file goes wrong.

1. It maps each config address, such as `google_compute_instance.gpu[0]`, to the real ID. Without that map, Terraform cannot tell that a resource already exists. Cloud APIs generally lack a query that answers "which resources did Terraform make?", so the state is the only place that answer lives.
2. It records metadata and dependency order. That matters most when you destroy a resource that is no longer in your config, because the file is the only record of what depended on what.
3. It caches attributes, so `plan` does not have to query every object. Terraform still refreshes by default, but the cache gives the plan a starting point and a record of the last known values.
4. It is a shared record. Together with locking, it supports collaboration, because two engineers can work on the same stack in turn without guessing what the other one did.

Keep three properties in mind. State is not a backup of your infrastructure, because it stores identifiers and attributes, not the data inside a bucket or a database. It is also not authoritative about reality, because the cloud is the source of truth and state is Terraform's last record of it. And it holds sensitive values in plaintext, including database passwords, private keys from `tls_private_key`, access keys Terraform created, secrets read through data sources, and even values marked `sensitive`. Anyone who can read state can often compromise the resources it describes.

### 2. Local state and its limits

Picture a laptop with a `terraform.tfstate` file in the working directory. For a quick experiment, you can live with that. For a team it breaks down fast. The file has no locking, no backup or versioning, and no access control. Two applies can corrupt it, secrets end up on laptops, and the file is easily lost or committed to Git. The first time a colleague runs `apply` from their own copy, the two copies diverge, and neither person knows which one is right.

By default, state is `terraform.tfstate` in the working directory, with a `.backup` file beside it. The backup is the previous version, written on each change, and it is a useful last resort but not a plan. **Never commit state to Git.** Use `.gitignore` for it, as covered in 4.1.

Yevgeniy Brikman details why this fails in Chapter 3 of *Terraform: Up and Running*, titled *How to Manage Terraform State*. Storing `terraform.tfstate` in version control fails for three concrete reasons, and each one has caused a real outage for real teams.

1. A developer can forget to run `git pull` before `terraform apply`, or forget `git push` afterward. A teammate's next apply can then roll back changes or create duplicate resources, because it works from a state that is out of date.
2. Git and GitHub have no way to lock `terraform.tfstate` while `terraform apply` is running. Two concurrent runs can corrupt the JSON state or race on cloud APIs, and neither run sees the other coming.
3. Every attribute of every Terraform resource is written in cleartext inside `terraform.tfstate`. Examples include `aws_db_instance.example.password`, TLS private keys and tokens. Commit the file to Git, and anyone with repository read access sees every secret, including the people who only needed to read the code.

Remote state is the baseline for anything shared. Remote means the file lives in a storage service that every runner can reach, and the service adds the locking and access control that Git cannot.

Read the diagram from top to bottom, so you see the order of each step. The runner takes the lock first, so no other run can start a change. It then reads and verifies the state, checking that the lineage and serial match what it expects, and only then changes the cloud resources. Finally it writes the new serial and releases the lock. If the runner crashes between steps three and four, the lock stays held, which is the situation section 4 deals with.

### 3. Remote backends

A backend tells Terraform two things: where state is stored, and whether operations run locally or remotely. Most backends store state and run operations on your machine or CI runner. HCP Terraform can also run them remotely, which means the plan and apply happen on the platform's machines. Choose the backend first, because the backend decides which locking and encryption features you get for free.

#### Amazon S3 (with locking)

Here is an S3 backend. It stores state in a bucket, and it can lock state either with a native lockfile or with DynamoDB. The settings below are what you would commit for an AI platform network stack, with the prod key and region named explicitly.

```hcl
terraform {
  backend "s3" {
    bucket         = "acme-tfstate-prod"
    key            = "ai-platform/network/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    kms_key_id     = "arn:aws:kms:us-east-1:123456789012:key/abcd-..."
    use_lockfile   = true                    # native S3 locking (newer Terraform/OpenTofu)
    # dynamodb_table = "acme-tfstate-lock"   # legacy locking via DynamoDB (deprecated in newer releases)
  }
}
```

Harden the bucket before you store anything in it. The reason is simple. The first write of state is the first time the bucket holds something you cannot afford to lose. In AWS, *Terraform: Up and Running* Chapter 3 uses four resources. Start with an `aws_s3_bucket` that has `lifecycle { prevent_destroy = true }`, so a stray `terraform destroy` cannot delete the bucket that holds every other state. Add `aws_s3_bucket_versioning` with `status = "Enabled"`, so every state write is kept as an S3 object version for instant rollback. If a bad apply corrupts the current state, you restore the previous version rather than rebuilding from memory.

Next, add `aws_s3_bucket_server_side_encryption_configuration` with `sse_algorithm = "AES256"` or `aws:kms`. Server-side encryption means S3 encrypts the file on disk, so a leaked disk image does not expose secrets. Then add `aws_s3_bucket_public_access_block`, with `block_public_acls = true`, `block_public_policy = true`, `ignore_public_acls = true` and `restrict_public_buckets = true`. These four switches stop a future policy mistake from making the bucket public.

For locking, you have two choices. You can use native S3 `.tflock` locking with `use_lockfile = true`, which needs Terraform 1.10+ or OpenTofu. A lock file is a small object that S3 creates while a run is active, and a second run sees it and waits. Or you can use an `aws_dynamodb_table` with `billing_mode = "PAY_PER_REQUEST"` and the primary key `hash_key = "LockID"` of type `"S"`. DynamoDB stores the lock as a row, and the row is deleted when the run finishes. The DynamoDB approach is the older one, and the newer releases are moving away from it.

Finally, add the rest of the protection. Bucket policies should limit principals, so only the CI role and a break-glass group can read the state. Access logging should be on, so you can see who read it. Lifecycle rules should cover noncurrent versions, so old versions are cleaned up on a schedule rather than piling up forever. For production, enable MFA delete or object lock, which stop anyone from removing versions without a second factor or a retention period. For disaster recovery, enable cross-region replication, so a regional outage does not take the state with it.

#### Google Cloud Storage

Here is a GCS backend. It keeps state under a prefix inside one bucket, so several stacks can share the bucket and still keep separate files.

```hcl
terraform {
  backend "gcs" {
    bucket = "acme-tfstate-prod"
    prefix = "ai-platform/network"           # state at <prefix>/default.tfstate (+ workspaces)
  }
}
```

Google Cloud Storage provides native locking and object versioning, and you should enable versioning, for the same reason as the S3 bucket. Use customer-managed encryption keys (CMEK) for encryption, which means your own key controls who can decrypt the state. Grant `roles/storage.objectAdmin` on the bucket only to the CI service account and a break-glass group, so ordinary engineers get no standing write access to state.

#### Backend rules and gotchas

A few rules trip people up when they write backend blocks, and each one has produced a confusing first-day error for someone on your team.

- A backend block cannot use variables or references, because Terraform reads it before it evaluates anything else. Use partial configuration instead, and pass the values at `init` with `-backend-config=key=value` or `-backend-config=backend.hcl`. This is also how one code base serves several environments, since each environment passes its own file.
- Changing backend settings needs `terraform init -reconfigure`, which switches without migrating state, or `-migrate-state`, which copies state to the new location. Picking the wrong one either leaves the old state behind or copies it when you did not mean to.
- Backend credentials are separate from provider credentials. Scope them to the state bucket only, so a leaked CI token for the state cannot also create cloud resources.
- In CI, authenticate with OIDC (4.2) and use no static keys.
- Bootstrapping has a chicken-and-egg problem, because the state bucket must exist before you use it, and creating it with a remote backend would need the bucket first. You can create it with a tiny bootstrap configuration that uses local state, then migrate that state into the bucket it created. You can also use a script, CloudFormation or a managed backend. Document and protect the bucket, with `prevent_destroy` and deletion protection on it, because it is the one resource everything else depends on.

Keep environment-specific backend settings in files outside the code.

```bash
# environment-specific backend settings kept outside code
terraform init -backend-config=backends/prod.hcl
# backends/prod.hcl
#   bucket = "acme-tfstate-prod"
#   key    = "ai-platform/network/terraform.tfstate"
#   region = "us-east-1"
```

Pass the file for the environment you want, and the same code base serves it. Harden the state bucket before the first `terraform apply` writes to it, because the first apply is the moment real state arrives.

### 4. Locking

Picture a CI job that starts an `apply` while a teammate's run is still going. Two applies against the same state can each read the old serial, write their own changes, and leave a state that matches neither run. Terraform guards against that with a lock. Any command that may write state first acquires a lock through the backend. Those commands include `plan` with refresh, `apply`, `destroy`, `import` and the `state` subcommands. A plan with refresh reads the state and may write it back, so it takes the lock too.

If another process already holds the lock, you see `Error acquiring the state lock`. The message gives you the lock ID, who holds it and when. Read that message before you act, because the holder may be a live apply that will finish in two minutes. Handle it with these habits.

- Wait rather than fail at once in CI, using `-lock-timeout=5m`. The timeout lets a short apply finish before the next run gives up.
- Never disable locking with `-lock=false`. The one exception is a read-only `plan` in a drift job, where you accept the risk. That plan is safe from corruption, but it may race with a running apply and report drift that is about to disappear.
- A crashed process can leave a stale lock, usually because a runner was killed in the middle of an apply. Check that nothing is running, including CI jobs and colleagues, then run `terraform force-unlock <LOCK_ID>`. For S3 lockfile or DynamoDB backends, you can also inspect and remove the lock object by hand. For GCS, delete the `.tflock` object. Removing a lock while a live apply still runs is how two writers end up in the same state.
- CI must also serialise applies per state, using concurrency groups or Atlantis locks, so stale plans do not pile up (4.2). A plan made before another apply is stale. Terraform refuses to apply a saved plan if the state has changed, and it reports "Saved plan is stale", which is the safety net doing its job.

In CI, wait with a lock timeout, and never switch locking off to get past a held lock.

### 5. State layout: how to split

Splitting state is a design choice, and you can get it wrong in two directions. Put the whole company in one state, and every plan refreshes thousands of resources, so plans become slow, while any change can touch anything. Split into many tiny states, and you end up with dependency tangles, where a network change needs three other states to be applied first. The usual rule is to split along blast radius, change frequency and ownership. A state that changes weekly should not share a file with a state that changes hourly, and a state that holds production data should not share a lock with a lab.

A layout like this one keeps each layer in its own state, so you can change one without touching the rest. The folders map directly to the state keys, so the path on disk tells you where the state lives.

```text
infra-live/
├── global/                 # identity, DNS root zone, state buckets (rarely changes)
│   └── iam/ dns/ tfstate-bootstrap/
├── prod/
│   ├── network/            # VPC, subnets, firewalls, peering (changes rarely)
│   ├── storage/            # buckets for datasets & checkpoints (never destroy casually)
│   ├── k8s-cluster/        # GKE/EKS/AKS or Slurm VMs (changes occasionally)
│   ├── gpu-pools/          # node pools & quotas (changes often)
│   └── observability/
├── staging/ ...
└── lab/ ...
modules/                    # reusable, versioned
```

Notice that each environment has its own folders, and the state paths follow those folders. When an engineer runs a plan in `prod/network`, the folder itself says which state will change, which is a safety feature in its own right.

Guidelines:

- Separate by lifecycle. Networks and IAM change rarely, and a routine node-pool change must not be able to destroy them. GPU capacity changes often. Datasets and checkpoint stores need protection, because losing a checkpoint can cost days of training.
- Separate environments into different states, accounts or projects, and credentials. Prod apply roles cannot be assumed by dev pipelines, so a mistake in a dev branch cannot reach production.
- Keep layers acyclic. Higher layers consume outputs from lower layers, never the reverse. A cycle means two states each wait for the other, and neither can be applied first.
- Keep each state small enough to plan in minutes, but large enough to avoid excessive wiring. Tools such as Terragrunt, Terraform stacks (HCP), Atlantis project configs or Terramate help orchestrate many states and their dependency order, so you do not hand-sequence them.
- Let keys and paths mirror the directory structure, such as `prod/network/terraform.tfstate`, so they are easy to find when something goes wrong at 2 a.m.

*Terraform: Up and Running* Chapter 3 takes a similar approach with its own top-level directories. It uses `stage/`, `prod/`, `mgmt/` and `global/`. The `mgmt/` directory holds a bastion host and a CI server, and `global/` holds IAM, Route 53 DNS and the S3 state bucket. Each environment splits into `vpc/`, `services/` (`webserver-cluster/`) and `data-stores/` (`mysql/`, `redis/`). The naming matches the blast radius, so `data-stores/` is visibly the place where a careless destroy would hurt most.

Inside every component folder, the files follow one convention. `main.tf` holds the resources, `variables.tf` the input variables, and `outputs.tf` the output values. `dependencies.tf` holds external `data` sources, so dependencies are visible at a glance. `providers.tf` holds the `provider` and `terraform` backend blocks.

Here is how the pieces connect when you wire them together. The `webserver-cluster` in `stage/services/webserver-cluster` needs the RDS database endpoint and the port created by `stage/data-stores/mysql`. It reads them read-only through `data "terraform_remote_state" "db"`, using `data.terraform_remote_state.db.outputs.address` for the endpoint. The port is `3306`. It passes both values into `templatefile("${path.module}/user-data.sh", { db_address = ..., db_port = ... })`, so the servers boot already knowing where the database lives. To run `plan` and `apply` across many folders without copy-pasting backend blocks, Terragrunt offers `terragrunt run-all`, which walks the folders in dependency order.

#### Sharing data across states

Sharing data across states decides how much access one team gives another. The network team owns the VPC and the GPU team needs its subnet ID, so something has to carry that ID across the boundary. The options below differ in how tightly they couple teams and how much state they expose. Each row is a different answer to "how much of my state do you need to see?"

| Mechanism | How | Trade-offs |
|---|---|---|
| `terraform_remote_state` data source | Reads another state's outputs | Gives read access to the whole state (including secrets); tight coupling to output names; permission to read entire state file |
| Provider data sources | Look up resources by name/tag/ID (`data "google_compute_network"`) | Loose coupling, no state access; relies on naming conventions |
| Published outputs to a parameter store | Write IDs to SSM Parameter Store / Secret Manager / Consul; read via data sources | Explicit contract; extra resource |
| Module composition in one root | Pass outputs as arguments | Same state (bigger blast radius) |
| Terraform stacks / `tfe_outputs` | Platform-managed | Platform dependency |

Use data sources or a parameter store across team boundaries. A data source or a parameter store exposes only the values someone chose to publish, which is the contract you want between teams. Use `terraform_remote_state` for tightly coupled layers that one team owns, where both sides change together and the coupling is intended. Restrict who can read each state, because reading remote state means reading its secrets, including values the other team never meant to share.

### 6. Workspaces and state keys

Workspaces let you keep several state files under one backend. In S3, a non-default workspace is stored at `env:/<workspace>/<key>`, so the same key under a different prefix holds a separate state. In GCS, it is stored at `<prefix>/<workspace>.tfstate`. Knowing where the file lands matters when you list a bucket and wonder why three copies of a key appear.

Workspaces share configuration and backend credentials, so the isolation is only logical, as covered in 4.18. If you use them anyway, pair each workspace with its own variable file, put the workspace name in resource names, and have CI check that the selected workspace matches the intended environment. A check in the pipeline is cheap, and it catches the wrong-target apply before it happens.

For production, choose separate directories, accounts or backends rather than workspaces. Production deserves a boundary that a wrong keystroke cannot cross.

### 8. Recovery scenarios

State will eventually go wrong, and the question is which path you take next. A calm decision now saves a long rebuild later. The table lists common failures and the first action for each, and it is worth printing for the team's on-call binder.

| Scenario | Action |
|---|---|
| **State file deleted/lost** (no versioning) | Restore from backup/versioned bucket or `.backup`; otherwise rebuild state by `import` of every resource (use import blocks and `-generate-config-out`), carefully verifying plans show no changes; costly, hence versioning and replication |
| **State is corrupted** or an apply was killed midway | The backend usually holds the last good version (versioning). Restore previous object version and rerun `plan`; partially created resources not in state need import or manual deletion; Terraform writes state incrementally during apply so most crashes lose little |
| **Resource deleted outside Terraform** | `plan` shows re-create; accept, or `state rm` if intentionally gone |
| **Resource created outside, same name** | `import`; or rename/delete the stray |
| **Stuck lock** | Verify no runs, `force-unlock` |
| **Saved plan stale** | Re-plan; ensure serialised pipeline |
| **Provider upgrade changed schema** | Read changelog; run `plan` on a copy; use `moved`/`state replace-provider`; upgrade states in order |
| **Two stacks manage the same resource** | Pick one owner; `removed`/`state rm` from the other |
| **Accidental `destroy` plan** | Do not apply; investigate (wrong workspace, wrong directory, variable). Use `prevent_destroy` on critical resources and review plans for destroys |
| **Secrets exposed through state/logs** | Rotate secrets, restrict access, check access logs, then fix design (4.22) |

Build backups in layers. A single copy in a single place is one mistake away from loss. Keep a versioned bucket with many versions, take periodic `terraform state pull` snapshots into a separate account, and replicate across regions. Then test the restore procedure on a scratch copy. State recovery only counts once you have practised it, because the first real restore is a bad time to learn which step you forgot.

### 9. Drift

Suppose someone hotfixes a setting in the console during an incident at 3 a.m. Nothing in your code says so, and the state still holds the old value. That gap between state and config on one side, and the real world on the other, is drift. It comes from console edits, autoscalers or controllers changing fields, other automation, provider-side defaults and manual hotfixes during incidents. Drift is not always a mistake. The hotfix may have been the right fix, and the question is whether the code should learn about it.

Start with the plan. `terraform plan` refreshes by default and shows drift as the changes needed to revert it. `terraform plan -refresh-only` shows only the real-world differences from state, without proposing any change to the infrastructure, and `terraform apply -refresh-only` writes those differences into state so the record catches up with reality.

- Schedule `terraform plan -detailed-exitcode` nightly for each environment (4.2). That flag makes the exit code say what the plan found: 0 for no changes, 2 for changes present, and 1 for an error. Alert on exit code 2, and assign owners to triage what it finds, so the alert leads to a decision rather than being ignored.
- Decide case by case. You can revert the drift by applying the intended config, when the hotfix was temporary. You can adopt it by editing the config to match, so the plan comes back clean, when the hotfix is the new truth. Or you can tolerate it with `lifecycle { ignore_changes = [...] }` for fields managed elsewhere, such as an autoscaler-managed `desired_size` or labels added by controllers.
- Reduce drift at the source. Keep console write access read-only for people in production, with audited break-glass access for emergencies. Use tags or labels to mark managed resources, so a person in the console can see that Terraform owns an object. Policy engines that deny out-of-band changes, and GitOps controllers where relevant, help too.
- Watch the refresh cost. Each refresh asks the provider about every object, so large states hit API rate limits. `-refresh=false` speeds up a plan, but it can plan against stale state, so use it sparingly and split large states instead.
- Some resources have write-only or computed fields that the provider cannot read back. These show perpetual diffs or hide drift, so check the provider docs before you trust a clean plan on that resource.

Here is a GPU node pool where the cluster autoscaler adjusts `node_count`, so Terraform ignores that one field. Without the `ignore_changes` line, every plan would propose to reset the pool to 2 nodes, and every apply would fight the autoscaler.

```hcl
resource "google_container_node_pool" "gpu" {
  # ...
  node_count = 2
  lifecycle {
    ignore_changes = [node_count]          # cluster autoscaler adjusts it
  }
}
```

Decide, for each drift item, whether to revert, adopt or tolerate it before the next apply.

### 10. Secrets and sensitive data in state

Assume that **anyone with state access can read every secret in it**. That assumption shapes every access decision that follows. As you set up access, control it with IAM. Separate read from write, use one bucket per environment, use KMS keys with audit trails, and allow no human access in production except break-glass. Break-glass means a documented emergency path that is logged and reviewed afterward, so the normal path stays closed.

`sensitive = true` only redacts CLI output. It does not encrypt state. Secrets get into state through `random_password`, `tls_private_key`, `aws_db_instance.password`, `aws_iam_access_key`, data sources that read from Vault or Secrets Manager, and provisioner outputs. Each of those writes the value to the file in full, even when the code never prints it.

The best fix is to avoid creating secrets in Terraform at all. Let the service generate them, store them in a secret manager, and reference them by ID. A reference holds only the ID, so the secret itself never enters state. Where your version supports them, use write-only or ephemeral arguments and ephemeral resources, which newer Terraform and OpenTofu releases offer, because those values exist during a run and are never saved. Use IAM database auth, OIDC or workload identity instead of passwords, and rotate secrets outside Terraform, so a rotation does not require a plan and apply.

State encryption at rest comes from the backend first. KMS and SSE are the baseline, and they protect the file on the storage side. OpenTofu also supports client-side state and plan encryption, which encrypts the file before it leaves the runner, using key providers such as a PBKDF2 passphrase, AWS KMS, GCP KMS and OpenBao. Client-side means even the storage operator sees only ciphertext. Terraform OSS relies on backend encryption.

Saved plan files contain sensitive values too. Treat plan artefacts as secrets, and control how long CI keeps them and who can access them. A plan artefact that sits in a public CI log for a week is as exposed as a state file in a public bucket.

`TF_LOG` output can contain secrets, so keep it off in shared CI logs. Debug logging prints the requests and responses, and those can carry the values you were trying to protect.

Keep secrets out of Terraform wherever a secret manager can hold them.

### 13. Common mistakes

Watch out for local state on laptops or in Git, and for a backend bucket with no versioning. Each of these is a quiet risk that becomes loud on the day something breaks. Disabling locking causes trouble too, because two runs can then write over each other with no warning. So does force-unlocking without checking who holds the lock, since the lock may belong to a live apply.

Avoid one giant state, and avoid hundreds of micro-states with circular data dependencies. Both extremes make changes slow or fragile. Do not use workspaces as your only production isolation, and do not share credentials across environments, because one shared credential turns every environment into the same blast radius.

Do not use `terraform_remote_state` everywhere. It grants broad state read where data sources would do, so the consuming team sees more than it needs. Also avoid hand-editing JSON state, running `state push` without a backup, and doing surgery during active CI, since a pipeline that starts mid-surgery can read a half-edited file.

Do not treat `sensitive = true` as encryption. Secrets that Terraform generates sit in state that everyone with read access can open.

Ignoring drift is a mistake that waits to show itself, usually on the day a plan wants to destroy a cluster. Avoid `ignore_changes = all`, because it stops Terraform from seeing any change at all, and do not ignore fields that hide real problems. Finally, make sure you have a tested recovery plan, a protected state bucket, and no accidental change to the backend `key`, which would start you with empty state.

Check your current layout against this list before the next change to the backend.

### 14. Interview angles

- "What is in the state file? Why is it sensitive? How do you protect it?"
- "Local versus remote state; what does a backend provide? How does locking work?"
- "How would you structure state for dev/stage/prod and for network/compute/storage?"
- "How do you move a resource between states without downtime?" (import + removed, clean plans.)
- "Someone deleted the state. What now?" (versioning/restore; rebuild by import.)
- "What is drift and how do you detect and handle it?"
- "`terraform_remote_state` vs data sources: trade-offs."
- "How do you handle secrets that Terraform must create?"
- "Two engineers apply at the same time. What prevents corruption?"

### Checkpoint questions (20)

<details>
<summary>1. What fields are stored inside `terraform.tfstate`, and how do `serial` and `lineage` prevent state corruption?</summary>

`terraform.tfstate` is a JSON document with these fields:
- **`version`** (`4`) and **`terraform_version`**.
- **`lineage`**: a random UUID created when the state is first initialized. It identifies this state's history.
- **`serial`**: an integer that increases on every state write.
- **`outputs`** and **`resources`**. Resources map each HCL address, such as `google_compute_instance.gpu[0]`, to its cloud provider ID and full attribute dictionary.

When Terraform writes state or runs `terraform state push`, it checks two things. The `lineage` must match, and the new `serial` must be strictly greater than the remote `serial`. If either check fails, Terraform refuses to overwrite another environment's state or a newer state version.
</details>

<details>
<summary>2. In *Terraform: Up and Running* Chapter 3, what are the three reasons you must NEVER store `terraform.tfstate` in Git?</summary>

1. Engineers inevitably forget to run `git pull` before `terraform apply`, or to run `git push` afterward. Teammates then apply against stale state and accidentally roll back or duplicate infrastructure.
2. Git servers do not lock `terraform.tfstate` while `terraform apply` is running. Two people or CI jobs can then change the same cloud resources at once.
3. Every attribute of every resource, such as RDS passwords and TLS keys, sits in plaintext inside `terraform.tfstate`. Committing it to Git leaks every secret to anyone who has cloned the repository.
</details>

<details>
<summary>3. How do you configure a production-hardened AWS S3 remote backend, and how does `use_lockfile = true` compare with `dynamodb_table` (*Terraform: Up and Running*, Chapter 3)?</summary>

Provision the S3 bucket with four resources, as the book does:
1. `aws_s3_bucket` with `lifecycle { prevent_destroy = true }`.
2. `aws_s3_bucket_versioning` (`status = "Enabled"`).
3. `aws_s3_bucket_server_side_encryption_configuration` (`AES256` or `aws:kms` with `kms_key_id`).
4. `aws_s3_bucket_public_access_block`, with all four `block_public_*` / `ignore_public_acls` / `restrict_public_buckets` flags set to `true`.

For locking, S3 used to need a separate `aws_dynamodb_table`, with `billing_mode = "PAY_PER_REQUEST"` and the primary key `hash_key = "LockID"` of type `"S"`. Newer Terraform (1.10+) and OpenTofu releases support native S3 locking with `use_lockfile = true`. That writes a `.tflock` object next to the `.tfstate` object, so DynamoDB is not needed.
</details>

<details>
<summary>4. How do you solve the \"chicken-and-egg\" problem when using Terraform to create the S3/GCS bucket that stores Terraform's own state (*Terraform: Up and Running*, Chapter 3)?</summary>

1. Create a small `global/s3/` bootstrap configuration that defines the S3 state bucket and the DynamoDB lock table, with no `backend "s3"` block at first.
2. Run `terraform init` and `terraform apply`. The bucket is created in the cloud, while state lives in a local `terraform.tfstate` file.
3. Add the `backend "s3" { ... }` block to `global/s3/main.tf`, then run **`terraform init -migrate-state`**. That copies the local `terraform.tfstate` into the new S3 bucket and deletes the local copy. If you ever need to destroy the state bucket in a lab, reverse the process. Remove the `backend "s3"` block, run `terraform init -migrate-state` to pull state back to local disk, and then run `terraform destroy`.
</details>

<details>
<summary>5. Why can't you use `var.bucket_name` inside a `backend "s3" {}` block, and how does Partial Backend Configuration (`-backend-config`) solve it (*Terraform: Up and Running*, Chapter 3)?</summary>

Terraform sets up the backend during `terraform init`, before it evaluates input variables, locals or modules. So `var.*` references are not allowed inside `backend {}` blocks in Terraform OSS. Partial configuration solves this. Keep only static or environment-specific keys in the block, such as `key = "network/terraform.tfstate"`. Pass the shared or per-environment settings, such as `bucket`, `region` and `encrypt`, at init time with **`terraform init -backend-config=backends/prod.hcl`**.
</details>

<details>
<summary>6. Contrast `terraform init -reconfigure` and `terraform init -migrate-state`.</summary>

- **`terraform init -migrate-state`** connects to the old backend and the new one. It copies your existing state into the new backend, after asking you to confirm.
- **`terraform init -reconfigure`** points `.terraform/` at the new backend without copying or migrating existing state. Use it when a local working directory should point at a remote backend that already holds state.
</details>

<details>
<summary>7. What happens when `terraform apply` encounters a held state lock, and what must you verify before running `terraform force-unlock <LOCK_ID>`?</summary>

Terraform prints `Error acquiring the state lock`, along with the **`LockID`**, the holder's identity (`Who`), the operation (`OperationTypeApply`) and the timestamp (`Created`). In CI, pass **`-lock-timeout=5m`** so jobs wait up to 5 minutes for an active run to finish. Suppose a runner crashed mid-apply, for example because it was OOM-killed or lost its network, and left an orphaned lock. First check your CI dashboard and ask teammates. Make sure no `terraform` process is actually running against that state. Only then run **`terraform force-unlock <LOCK_ID>`**.
</details>

<details>
<summary>8. Why does `terraform apply tfplan` fail with `Saved plan is stale`, and why is that a critical safety feature?</summary>

`terraform plan -out=tfplan` writes a binary plan that records the exact **`serial`** of `terraform.tfstate` at the moment the plan was computed. If another PR or operator changes the state before `terraform apply tfplan` runs, the remote `serial` goes up. Terraform then refuses to apply `tfplan` with `Saved plan is stale`. That protects you, because a diff computed against an older state could overwrite or conflict with the changes made in between.
</details>

<details>
<summary>9. Why should you split a platform's Terraform state by environment and lifecycle layer (`network/`, `storage/`, `k8s-cluster/`, `gpu-pools/`) instead of using one giant root module?</summary>

A single state file for an entire company causes three serious problems, as *Terraform: Up and Running* Chapter 3 explains.
1. The blast radius is huge. A typo or a broken variable made while scaling a routine `gpu-pools` node group could modify or destroy the production `network` VPC or the `storage` checkpoint buckets.
2. Plans are slow, and they throttle cloud API quotas. Refreshing 3,000 resources on every `terraform plan` takes 10+ minutes.
3. Lock contention blocks ownership. Ten engineers across networking, storage and compute teams keep blocking one another on a single state lock. Splitting by environment, such as `prod/`, `staging/` and `lab/`, and by lifecycle layer, such as `network/`, `storage/`, `k8s-cluster/` and `gpu-pools/`, isolates blast radius, permissions and plan times.
</details>

<details>
<summary>10. Compare sharing data between Terraform states via `terraform_remote_state` vs. Provider `data` Sources vs. Parameter Store.</summary>

- **`data "terraform_remote_state" "net"`** (*Terraform: Up and Running*, Chapter 3) reads the `outputs` block directly from another state file, such as `data.terraform_remote_state.net.outputs.vpc_id`. The drawback is that the consumer needs IAM read access to the entire producer `.tfstate` file, including any plaintext secrets in it. It also ties the consumer code to the producer's output names.
- **Provider `data` sources**, such as `data "google_compute_network" "fabric" { name = "prod-vpc" }`, query the cloud API by name or tags. They need no access to the producer's `.tfstate` file.
- **SSM Parameter Store, Secret Manager or Consul** let the producer write specific, non-secret IDs with `aws_ssm_parameter`. Consumers read them with `data "aws_ssm_parameter"`, under fine-grained IAM per path.
</details>

<details>
<summary>11. How do S3 and GCS store state files when you create multiple CLI Workspaces (`terraform workspace new staging`), and what are the drawbacks (*Terraform: Up and Running*, Chapter 3)?</summary>

- **Storage paths:** The `default` workspace lives at `<key>`, such as `ai-platform/network/terraform.tfstate` in S3 or `<prefix>/default.tfstate` in GCS. Non-default workspaces are stored under **`env:/<workspace>/<key>`** in S3, or as `<prefix>/<workspace>.tfstate` in GCS.
- **Drawbacks:** All workspaces share the same S3 bucket, the same IAM credentials and the same source code. An example is `instance_type = terraform.workspace == "default" ? "t2.medium" : "t2.micro"`. The active workspace is invisible in the files unless you run `terraform workspace show`, so it is easy to run `terraform destroy` in `prod` by mistake.
</details>

<details>
<summary>12. Walk through the 4-step declarative procedure to split a resource (`aws_s3_bucket.checkpoints`) from State A into State B with zero downtime.</summary>

Never delete and recreate a stateful resource just to move it between states. Follow these four steps.
1. In State B, copy the `resource "aws_s3_bucket" "checkpoints"` block and add an **`import { to = aws_s3_bucket.checkpoints, id = "acme-ml-checkpoints-prod" }`** block.
2. Apply State B. Run `terraform plan` and check for `1 to import, 0 to add, 0 to change, 0 to destroy`. Then run `terraform apply`, so State B tracks the bucket.
3. In State A, remove the `resource` block and replace it with **`removed { from = aws_s3_bucket.checkpoints; lifecycle { destroy = false } }`**.
4. Apply State A. Run `terraform plan` and check for `1 to forget, 0 to destroy`. Then run `terraform apply`. Remove the `import` and `removed` blocks in the next cleanup commit.
</details>

<details>
<summary>13. Compare `terraform state rm ADDR` with `terraform destroy -target=ADDR`.</summary>

- **`terraform state rm ADDR`** (or a `removed { lifecycle { destroy = false } }` block) removes the resource entry from **`terraform.tfstate` only**. The real cloud resource keeps running untouched, because Terraform simply forgets it.
- **`terraform destroy -target=ADDR`** calls the cloud provider API to permanently delete the real cloud resource, then removes it from state.
</details>

<details>
<summary>14. What happens if someone deletes `terraform.tfstate` from an S3/GCS bucket, and how do you recover?</summary>

- **With bucket versioning enabled (best practice):** List the object versions with `aws s3api list-object-versions --bucket acme-tfstate-prod --prefix ...`. Then copy or restore the version ID just before the current one as the current object. Run `terraform plan`, which should report `No changes`.
- **Without bucket versioning or backups:** Every cloud resource still runs, but Terraform has lost its mapping. Write `import {}` blocks for every existing resource ID. Run `terraform plan` and `apply` until the state is rebuilt and `terraform plan` reports `No changes`.
</details>

<details>
<summary>15. When `terraform plan` detects out-of-band drift, what are the three ways to resolve it?</summary>

1. Revert the drift, so Git stays the source of truth. Run `terraform apply`, and Terraform overwrites the manual console change with what your `.tf` files specify.
2. Adopt the drift and accept the emergency change. Update the `.tf` file to match the live setting, optionally run `terraform apply -refresh-only`, and then confirm that `terraform plan` shows `No changes`.
3. Tolerate fields that an external controller owns. When the Kubernetes Cluster Autoscaler adjusts `node_count` on `google_container_node_pool.gpu`, add `lifecycle { ignore_changes = [node_count] }`.
</details>

<details>
<summary>16. Why is `lifecycle { ignore_changes = all }` dangerous?</summary>

Setting `ignore_changes = all` tells Terraform to ignore every attribute change on that resource after its initial creation. Updates to security groups, images, disk sizes or IAM roles in your `.tf` file are then silently skipped during `plan` and `apply`, which turns Git into a lie. List only the externally managed attributes, such as `ignore_changes = [node_count]`.
</details>

<details>
<summary>17. What happens if you change the `key` (or `prefix`) in your `backend "s3"` block without running `-migrate-state`?</summary>

If you change `key = "network/terraform.tfstate"` to `key = "prod/network/terraform.tfstate"` and run `terraform init -reconfigure`, Terraform finds no file at the new key. It starts a brand-new empty state. The next `plan` proposes creating duplicates of every resource in the stack, and the old state file stays orphaned at the old key. When you rename state keys, always use **`terraform init -migrate-state`**.
</details>

<details>
<summary>18. Which Terraform resources and data sources commonly leak plaintext secrets into `terraform.tfstate`, and how do you avoid them?</summary>

Common culprits are `random_password`, `tls_private_key`, `aws_iam_access_key`, `aws_db_instance.password`, and `data "vault_generic_secret"` or `data "google_secret_manager_secret_version"`. To avoid them:
1. Use passwordless workload identity, OIDC or IAM database authentication, so no static password or key exists at all.
2. Let the cloud service manage the secret. With AWS RDS, `manage_master_user_password = true` stores and rotates the password in AWS Secrets Manager, and Terraform never sees the plaintext value.
3. Use ephemeral variables and resources, and write-only arguments such as `password_wo`, in newer Terraform (1.10+/1.11+) and OpenTofu. Or enable OpenTofu client-side state encryption.
</details>

<details>
<summary>19. How does OpenTofu client-side state and plan encryption work compared to S3/GCS bucket encryption?</summary>

- **S3 and GCS bucket encryption** (SSE-KMS or CMEK) encrypts the state file at rest on the provider's disks. But anyone with `GetObject` permission on S3 or GCS receives the decrypted plaintext JSON over HTTPS.
- **OpenTofu client-side state and plan encryption** uses a block like `terraform { encryption { key_provider "aws_kms" ... method "aes_gcm" ... state { method = ... } plan { method = ... } } }`. It encrypts `terraform.tfstate` and saved `tfplan` files with AES-GCM on the client, before upload. The object in the bucket is ciphertext, so an attacker with bucket read access cannot read state without KMS decrypt permissions.
</details>

<details>
<summary>20. What does `terraform state replace-provider` do during a provider migration?</summary>

When a provider changes its registry namespace or source address, the state still refers to the old one. For example, a legacy `registry.terraform.io/-/aws`, or a forked provider namespace, can move to `registry.terraform.io/hashicorp/aws`. Run **`terraform state replace-provider <from_provider_fqn> <to_provider_fqn>`**. It updates every provider reference in the state file in place, without recreating any resources.
</details>

## 4.20 Terraform modules and reusable infrastructure

### 1. What a module is

Open a repository for a new environment and you will usually find a `main.tf` full of `module` blocks. When you run `terraform plan` in that directory, Terraform reads every `.tf` file it finds there. Some of those files call other directories as modules. Every Terraform configuration is a module, and the directory where you run commands is the **root module**. Think of the root as the main program that calls the helpers.

Any other directory of `.tf` files that the root calls with a `module` block is a **child module**. A module takes **inputs**, which are variables, and returns **outputs**. Calling it works like calling a function. Arguments go in, results come out, and the internals stay hidden from the caller. Its resources stay namespaced, so `module.network.google_compute_network.this` names one resource inside the `network` module. That prefix matters later, when you read a plan or the state file, because it tells you which module owns a resource.

The diagram shows how a root wires its child modules together. Read it from the top. The root calls each child module once and passes values between them. Each arrow is a value that one module hands to the next, such as a network ID that the cluster needs before it can be created. Nothing in the cluster module looks up the network by name.

This is the same wiring in HCL. The GPU pool gets its subnet from `module.network` and never looks the network up by name. The wiring is the whole point, so it is worth reading slowly.

```hcl
module "network" {
  source = "../../modules/network"          # local path

  name       = "ai-prod"
  region     = var.region
  cidr_block = "10.20.0.0/16"
  mtu        = 8896
  labels     = local.labels
}

module "gpu_pool" {
  source   = "git::https://git.example.com/platform/terraform-modules.git//gke-gpu-pool?ref=v2.3.1"
  for_each = var.gpu_pools                  # one pool per key

  cluster_name = module.cluster.name
  name         = each.key
  machine_type = each.value.machine_type
  gpu_type     = each.value.gpu_type
  gpu_count    = each.value.gpu_count
  min_nodes    = each.value.min_nodes
  max_nodes    = each.value.max_nodes
  subnet_id    = module.network.subnet_ids["compute"]
}
```

Here is what happens when you run `terraform plan` on that root. Terraform sees that `module "gpu_pool"` refers to `module.network` and `module.cluster`, so it orders the work from those references alone. The network module comes first in the graph. The pool then reads `module.network.subnet_ids["compute"]` and receives that value as its `subnet_id`. It also needs a cluster name, so it waits for `module.cluster` to produce one. You never write this order down by hand. If the pool suddenly stops getting a subnet, look at the reference first, because the pool's own code is usually fine.

### 2. Anatomy of a good module

Good modules look the same every time, and that sameness is the point. Picture an on-call engineer at 2 a.m. who needs to change the autoscaling bounds of a GPU pool. If every module has the same shape, that engineer knows at once that the inputs are in `variables.tf` and the resources are in `main.tf`. Nobody has to hunt through the repository while the pager keeps ringing. The tree below shows the files that a GPU pool module needs.

```text
modules/gke-gpu-pool/
├── main.tf          # resources
├── variables.tf     # inputs: types, descriptions, validation
├── outputs.tf       # outputs
├── versions.tf      # required_version, required_providers (constraints, NOT provider config)
├── locals.tf        # internal derivations (optional)
├── README.md        # purpose, usage example, inputs/outputs (generate with terraform-docs)
├── examples/        # runnable examples used as tests and documentation
│   ├── basic/main.tf
│   └── multi-pool/main.tf
├── tests/           # *.tftest.hcl and/or Go tests
└── CHANGELOG.md
```

Each file has one job, and the split follows what a reader needs to find. A reader who wants to know what a caller must supply opens `variables.tf` first. A reader who wants to know what the module hands back opens `outputs.tf`. The `versions.tf` file declares which provider versions are needed, without configuring any provider. The interface is the part other teams call, so it deserves the most care. Once other teams depend on it, every change to it becomes expensive.

#### Interface design

Start with the interface, because the people who call the module only ever see that part. The `name` variable below shows how a module rejects bad input before anything is planned. Suppose a caller types `GPU_Pool_1` as the pool name. Without validation, the cloud API rejects the name halfway through an apply, after other resources were already created. With the `validation` block, Terraform stops during planning and prints the message you wrote.

```hcl
# variables.tf
variable "name" {
  type        = string
  description = "Node pool name (unique within the cluster)."
  validation {
    condition     = can(regex("^[a-z]([-a-z0-9]{0,38}[a-z0-9])?$", var.name))
    error_message = "name must be a valid DNS label up to 40 characters."
  }
}

variable "gpu_type" {
  type        = string
  description = "Accelerator type, e.g. nvidia-h100-80gb."
  default     = null
}

variable "gpu_count" {
  type        = number
  description = "GPUs per node (0 for CPU pools)."
  default     = 0
  validation {
    condition     = contains([0, 1, 2, 4, 8], var.gpu_count)
    error_message = "gpu_count must be 0, 1, 2, 4 or 8."
  }
}

variable "taints" {
  type = list(object({
    key    = string
    value  = string
    effect = string
  }))
  default = []
}

variable "labels" {
  type    = map(string)
  default = {}
}
```

Walk through the `gpu_count` rule once, slowly. A caller sets `gpu_count` to 3, because they want three GPUs per node. The condition asks whether 3 appears in the list `[0, 1, 2, 4, 8]`. It does not, so the check fails, and Terraform prints `gpu_count must be 0, 1, 2, 4 or 8.` The caller changes the value to 4 or 8, and the plan goes on. The list stands in for the node shapes your platform team supports, so the rule protects callers from a shape nobody can run.

The resource itself is easier to read once the interface is clear. Each input feeds one part of the resource, so you can trace a variable to the argument it controls. The `lifecycle` block adds a `precondition` that refuses a GPU pool with a count above zero and no GPU type. A precondition differs from a variable validation in one way. It can look at several values together, such as `var.gpu_count` and `var.gpu_type` at once.

```hcl
# main.tf
resource "google_container_node_pool" "this" {
  name     = var.name
  cluster  = var.cluster_name
  location = var.location

  autoscaling {
    min_node_count = var.min_nodes
    max_node_count = var.max_nodes
  }

  node_config {
    machine_type = var.machine_type
    labels       = merge(var.labels, { pool = var.name })

    dynamic "guest_accelerator" {
      for_each = var.gpu_count > 0 ? [1] : []
      content {
        type  = var.gpu_type
        count = var.gpu_count
        gpu_driver_installation_config { gpu_driver_version = "LATEST" }
      }
    }

    dynamic "taint" {
      for_each = var.taints
      content {
        key    = taint.value.key
        value  = taint.value.value
        effect = taint.value.effect
      }
    }
  }

  lifecycle {
    ignore_changes = [initial_node_count]
    precondition {
      condition     = var.gpu_count == 0 || var.gpu_type != null
      error_message = "gpu_type is required when gpu_count > 0."
    }
  }
}

# outputs.tf
output "id"   { value = google_container_node_pool.this.id }
output "name" { value = google_container_node_pool.this.name }
```

The outputs are short on purpose. They expose only `id` and `name`, not the whole resource. Imagine a caller that reaches through your module and reads the labels of an internal node pool directly. When you later restructure that internal argument, the caller breaks, and nobody on your team knew they depended on it. Two small outputs give callers what they need and leave you room to change everything else.

The rules below come from one kind of mistake, made in different places. A module grows past what anyone can change safely, and every new caller locks in a little more of its shape.

**Keep the interface small, typed and contractual.** Every variable is a public API, which means you must support it, document it and version it. A caller who sets ten knobs they never needed carries those knobs forever. So expose the settings that really vary between uses, hide the implementation details, and give sensible defaults. Require only the inputs the module cannot guess for itself.

Types and validation catch a mistake at plan time, when the message is still useful, instead of at apply time, when half-built infrastructure is already running. Object types with `optional()` defaults need Terraform 1.3 or later. The `validation`, `precondition` and `postcondition` blocks do the checking, and a good `description` doubles as documentation, because it appears in the generated README.

Treat outputs as the contract. Output IDs, names, ARNs or self-links, endpoints and structured maps that other modules consume, and mark secrets `sensitive`. A contract only works when the consumer never needs your resource internals. Avoid outputting whole resources unless you mean to, because that couples consumers to the provider schema.

**Keep provider configuration out of reusable modules.** Think of a provider block as the power outlet in a building. A reusable module should be a lamp that works in any outlet, so the caller decides which outlet to use. Declare requirements in `required_providers`, and let the caller pass configured providers with `providers = { google = google.eu }`. A module with `provider` blocks is hard to use with `count` or `for_each`, and it complicates deletion. Use `configuration_aliases` when a module needs several providers. Modules that contain `provider` blocks or `configuration_aliases` have restrictions on `count` and `for_each`, so design the module so the caller can repeat it.

**Give each module one responsibility, and add value.** A network, a storage bucket, a node pool and an IAM role each deserve their own module. A platform module that does everything is hard to evolve, so compose small modules in the root instead. A module that forwards 30 variables to `aws_instance` adds indirection and no policy. Picture a reviewer who opens that wrapper and finds the same thirty arguments they could have read in the provider docs. Add value by encoding conventions such as naming, tags, labels, encryption defaults and logging, or by adding validations and companion resources. A bucket module that sets encryption, versioning and labels once means every caller gets those defaults without remembering them.

Make the module secure by default, with private access, encryption and deletion protection for stateful resources. The safe choice should be the default, and the risky choice should be an explicit input. A caller who forgets a setting should get private access, not public access. Allow overrides on purpose, through named inputs, not through a catch-all `extra_config` map that bypasses validation.

**Keep the module stable.** Think of each resource name inside a module as an address in the state file. Rename one, and Terraform believes the old thing is gone and a new thing should appear, even though nothing changed in the cloud. Renaming a resource inside a module is a breaking change for users' state. When you refactor, add `moved` blocks inside the module, because they travel with the module version. Accept IDs as inputs instead of looking things up by name, unless lookup is the module's job, because loose coupling makes the module easier to test. Avoid `timestamp()`, and avoid random values unless you use `random_*` resources. Derive `for_each` keys from static inputs, never from values unknown at plan time.

Three gotchas from *Terraform: Up and Running*, chapter 4, catch almost every team once. Each one looks harmless in a small test, and each one breaks only when a second caller shows up.

The first is file paths. When a module calls `file(...)` or `templatefile(...)`, Terraform resolves relative paths from the root module directory, not from the child module directory. The mistake hides well, because the module works fine when you test it from its own folder. Suppose `modules/services/webserver-cluster/main.tf` writes `templatefile("user-data.sh", ...)`, and a root in `stage/services/webserver-cluster/` calls it. Terraform fails, because `user-data.sh` is not in `stage/`. Prefix module-internal files with `${path.module}/user-data.sh`. Here `path.module` is the directory of the module where the expression is written. `path.root` is the root module directory, and `path.cwd` is the current working directory.

The second is inline blocks against separate resources. Resources such as `aws_security_group`, `aws_route_table` and `aws_network_acl` accept rules either as inline blocks or as standalone resources. Suppose your module uses inline `ingress {}` blocks. A caller in `stage` then attaches an extra `aws_security_group_rule` on port `12345` to `module.webserver_cluster.alb_security_group_id`. The inline block and the standalone rule overwrite each other on alternating `terraform apply` runs. The first apply removes the extra rule, and the next apply adds it back, so the plan never settles. Inside reusable modules, always use separate `aws_security_group_rule`, `aws_route` and `aws_network_acl_rule` resources, which reference their group with `security_group_id = aws_security_group.alb.id`. Callers can then extend them safely.

The third is constants and extension points. Put internal constants such as `http_port = 80` and `all_ips = ["0.0.0.0/0"]` in a `locals` block, not in variables, when callers should not override them. Export identifiers such as `asg_name` and `alb_security_group_id` as outputs. A caller can then attach environment-specific resources, such as the `prod` schedule actions `scale_out_during_business_hours` at `0 9 * * *` and `scale_in_at_night` at `0 17 * * *`, without environment conditionals in the module.

Decide which knobs are public before you publish a module, because every public variable becomes a promise you must keep. Make that decision on paper before the first release. Ask which values a second team will really want to change, and make only those public. Everything else stays a local detail that you can change freely.

### 3. Composition patterns

A team that copies one root configuration for each environment soon finds the copies disagree. Composition patterns keep each root thin, so the shared logic lives in modules instead. Think of a root as the conductor of an orchestra. It decides which section plays and when, but it does not play the instruments itself. These are the patterns to reach for.

- Keep the root module as a composition layer. Environment directories mostly contain module calls and environment-specific values, such as `envs/prod/main.tf` and `terraform.tfvars`. They also hold the backend and provider configuration. Keep logic out of roots, because a fix made inside one root has to be copied by hand into every other root.
- Use dependency inversion. Modules take IDs as inputs, such as `subnet_id`, instead of creating or looking up the network themselves. The same module then works in different topologies, and a unit test can pass a dummy ID without building a real network.
- Build layered stacks, as in 4.19. A `network` stack's outputs feed the `cluster` stack through data sources, and modules are used inside each stack.
- Write convention modules. A small `labels` or `naming` module returns the standard names and tags that every other module uses, so two teams never invent two spellings for the same label.
- Add facade modules after the building blocks settle. A facade composes several lower-level modules, such as `ai-training-environment`, which combines network, storage, cluster, pools and observability into one golden path. Keep the facade thin, and keep the building blocks usable on their own.
- Make roots data-driven. A root reads a YAML or JSON file of pools or tenants with `yamldecode(file("pools.yaml"))` and runs `for_each` over the result. Adding a pool becomes a data change that a reviewer can check without knowing HCL.

The locals block below reads the pool definitions from a file, so the root never hard-codes them. Each entry becomes one `gpu_pool` module instance, keyed by its name. Read it as a loop over a table. Each row of the YAML file is one pool, and each row turns into one call of the module.

```hcl
locals {
  pools = yamldecode(file("${path.module}/gpu-pools.yaml"))
}
module "gpu_pool" {
  source       = "../../modules/gke-gpu-pool"
  for_each     = local.pools
  cluster_name = module.cluster.name
  name         = each.key
  machine_type = each.value.machine_type
  gpu_type     = try(each.value.gpu_type, null)
  gpu_count    = try(each.value.gpu_count, 0)
  min_nodes    = each.value.min_nodes
  max_nodes    = each.value.max_nodes
}
```

Suppose the YAML file holds two entries, `h100-train` and `a100-infer`. Terraform turns them into `module.gpu_pool["h100-train"]` and `module.gpu_pool["a100-infer"]`. When a reviewer adds a third entry, the plan shows exactly one new instance, and the other two stay untouched.

#### Passing providers and multi-region

Picture a platform that runs one training cluster in the United States and another in Europe. Each region needs its own provider configuration, because the region setting lives there. A root can configure the same provider twice, once per region. It then hands one of them to each module call, so the same module code builds both pools.

```hcl
provider "google" {
  alias  = "us"
  region = "us-central1"
}
provider "google" {
  alias  = "eu"
  region = "europe-west4"
}

module "pool_us" {
  source    = "../../modules/gke-gpu-pool"
  providers = { google = google.us }
  # ...
}
module "pool_eu" {
  source    = "../../modules/gke-gpu-pool"
  providers = { google = google.eu }
  # ...
}
```

You cannot choose a provider per instance inside `for_each`, because provider mappings are static. Terraform fixes them while it reads the configuration, so a loop cannot pick a different region for each key. You have two honest options. Repeat the module call for each region, which is explicit and easy to read, or use a separate stack per region, which keeps each region's state apart. Decide which of the two you want before the platform grows, because the choice is much harder to undo once both regions hold state.

### 7. Anti-patterns

Most anti-patterns look harmless in a single change. They hurt when the module grows or when you need to upgrade it. Picture a reviewer who opens a pull request that adds one more boolean to a module. The change looks small, and only the sum of many such changes is painful. A God module with 150 variables is hard to review, and every consumer must learn all of them.

- A God module has 150 variables and nested conditionals. A mega-wrapper re-exports every argument of one resource. Both are hard to change safely.
- Providers configured inside child modules make those modules hard to reuse, count or delete.
- Hidden global dependencies hurt too. A module that reads environment variables, hard-codes project IDs, regions or account IDs, or looks up resources it does not own is hard to move.
- Count-based indexing breaks for things that can be reordered. Use `for_each` with stable keys instead.
- Conditional resource creation toggles, such as `create_x`, appear everywhere. Each boolean doubles the test matrix, so prefer separate modules or composition.
- Unpinned module versions are risky in production roots, especially `ref=main`.
- Changing resource names or addresses inside a module release, without `moved` blocks, breaks consumers.
- Secrets passed as inputs or outputs need `sensitive`, and you must think about state exposure, which 4.22 covers.
- Modules that hide dangerous behavior, such as auto-destroy or public exposure, behind friendly names mislead their callers.
- Copy-pasted modules drift as their forks diverge. Monorepo modules edited in place also affect every environment that references them by path, so the next plan changes all of them.
- Environment-specific branches in a shared module, such as `if var.env == "prod"`, hide behavior inside library code. Pass explicit inputs instead.
- Over-abstracting too early is risky, so wait until you have seen the pattern three times. The rule of three is a habit, not a law, but it protects you from guessing the wrong abstraction.

When you spot one of these in a review, ask whether a smaller module or an explicit input would remove it. Usually one of the two does.

### 10. Common mistakes

Picture a module that began as a quick fix and became the shared dependency for six teams. Its problems usually trace back to a few habits. Watch for these in your own work, because they are easy to fall into when a deadline is close.

- Designing modules before you understand the pattern, or never extracting code that repeats.
- Declaring variables without types or descriptions, skipping validation, and setting surprising defaults.
- Outputting everything, or nothing at all.
- Making breaking changes under the same version number, or referencing branches.
- Hiding state-destroying behavior, or leaving `prevent_destroy` off irreplaceable resources.
- Configuring providers inside modules, or hard-coding environment values.
- Testing only by running `apply`, and doing that in production.
- Treating the module registry as a dumping ground without an owner.

Pick the mistake that appears most often in your repositories, and fix that one first. Fixing the most common habit usually removes more pain than fixing the most dramatic one.

### 11. Interview angles

Interviewers ask these questions because each answer shows whether you have run modules in production, not just read about them. Use these questions to check your understanding before an interview. Try to answer each one in your own words, out loud, as if a colleague were listening.

- "What is a module? How do you design its interface?"
- "Root module vs child module; how do you compose?"
- "How do you version and upgrade modules without breaking production?"
- "Why shouldn't child modules configure providers?"
- "`count` vs `for_each` in modules; why do keys matter?"
- "How do you test a Terraform module?"
- "How would you provide a standard GPU training environment to ten teams?" A good answer uses a facade of building-block modules, plus validation, policy and versioning.
- "A module upgrade wants to destroy the cluster. What do you do?" Stop, check for `moved` blocks, read the changelog, and plan in a lower environment.

The last question ties the whole chapter together, so practice that one first. A calm answer to it shows that you know how to protect state, review changes and move one environment at a time.

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a Root Module and a Child Module in Terraform, and how are resources inside a child module addressed in `terraform.tfstate`?</summary>

The **root module** is the working directory where you run `terraform init`, `plan` and `apply`. It holds the `backend` configuration, the `provider` configurations and the top-level `module` calls. A **child module** is any module called from a `module "<name>" { source = "..." }` block. Each resource inside `module "network"` is stored in `terraform.tfstate` under **`module.network.<resource_type>.<resource_name>`**, for example `module.network.google_compute_network.this`. The caller reads the module's outputs as **`module.network.<output_name>`**.
</details>

<details>
<summary>2. In *Terraform: Up and Running* Chapter 4, why must a child module use `${path.module}` when referencing files with `file()` or `templatefile()`?</summary>

Terraform resolves a relative file path, such as `templatefile("user-data.sh", ...)`, from the root module directory (`path.root`) where you run `terraform plan`. It does not resolve it from the child module's folder, so you must point at the child folder yourself. Writing `${path.module}/user-data.sh` makes Terraform look in the child module's own directory. Here `path.root` is the root module directory, and `path.cwd` is the current working directory.
</details>

<details>
<summary>3. Why does *Terraform: Up and Running* Chapter 4 warn against using inline `ingress {}` / `egress {}` blocks inside `aws_security_group` in a reusable module?</summary>

Inline `ingress {}` and `egress {}` blocks make `aws_security_group` own the complete list of rules. Suppose a consumer in `staging` attaches a standalone **`aws_security_group_rule`** (`allow_testing_inbound` on port `12345`) that references `module.webserver_cluster.alb_security_group_id`. The next `apply` deletes that standalone rule, and the run after that re-adds it. The two then fight in an endless flip-flop. Define rules as separate **`aws_security_group_rule`**, `aws_route` or `aws_network_acl_rule` resources inside reusable modules instead.
</details>

<details>
<summary>4. When designing a module, what belongs in `variables.tf` versus `locals.tf` (*Terraform: Up and Running* Chapter 4)?</summary>

- **`variables.tf` (Module Inputs):** This file defines the module's **public API**. It holds the parameters that legitimately vary across environments or callers, such as `name`, `machine_type`, `gpu_type`, `gpu_count`, `min_nodes` and `max_nodes`.
- **`locals.tf` (Internal Constants & Derivations):** This file holds internal named values, such as `http_port = 80` or `common_labels = merge(...)`. They remove magic numbers from `main.tf` without exposing them as input variables that callers could override.
</details>

<details>
<summary>5. Why must reusable child modules NEVER contain `provider "..." {}` configuration blocks, and how do you pass providers instead?</summary>

A `provider` configuration block, which sets `region`, `project` or credentials, belongs only in the **root module**. A child module with its own `provider` block causes two problems. Callers cannot use `count`, `for_each` or `depends_on` on that `module` block. Removing the `module` block also fails until the provider block is present in the root. Instead, the child module declares only version constraints in `versions.tf`, using `required_providers`. Add `configuration_aliases = [google.replica]` when it needs several providers. The root then passes configured providers with **`providers = { google = google.eu }`**.
</details>

<details>
<summary>6. Compare `validation {}` blocks on input variables with `precondition {}` and `postcondition {}` blocks inside `lifecycle {}`.</summary>

- **Variable `validation {}` block:** This checks one input variable on its own, such as `var.gpu_count` being in `[0, 1, 2, 4, 8]`, or `var.name` matching a DNS regex. Before Terraform 1.9, a `validation` block can reference only its own `var.<self>`.
- **Resource/data `lifecycle { precondition {} }`:** This checks conditions across several variables, locals or data sources before a resource is created or updated. An example is `condition = var.gpu_count == 0 || var.gpu_type != null`, which requires a `gpu_type` whenever `gpu_count` is above zero.
- **Resource/data `lifecycle { postcondition {} }`:** This checks properties of the real, computed resource after it is read or applied, such as `self.status`.
</details>

<details>
<summary>7. What makes a \"thin wrapper module\" an anti-pattern versus a high-value module like `modules/checkpoint-bucket`?</summary>

- **Thin wrapper anti-pattern:** This is a module that wraps one `google_storage_bucket` resource and exposes 35 pass-through variables, one for each provider argument. It adds indirection without enforcing any organizational standard.
- **High-value module (`modules/checkpoint-bucket`):** This module sets security and operational policy by default. It turns on `uniform_bucket_level_access = true`, `public_access_prevention = "enforced"` and `versioning { enabled = true }`. It also sets `lifecycle { prevent_destroy = true }`, KMS encryption, retention rules for archived versions and `google_storage_bucket_iam_member` bindings. Callers see just 5 clean inputs.
</details>

<details>
<summary>8. Why is writing `if var.env == "prod"` inside a shared module an anti-pattern, and how did *Terraform: Up and Running* Chapter 4 attach production-only autoscaling schedules?</summary>

Hardcoding environment names, such as `var.env == "prod" ? ...`, hides environment behavior inside library code. It also breaks as soon as a team adds `staging-eu`, `preprod` or `bench`. Instead, expose explicit inputs, such as `min_nodes`, `max_nodes` and `enable_deletion_protection`, and let each environment's root module set them. Export resource IDs and names as module outputs, such as `output "asg_name"`. The `prod` root module can then add its own companion resources. For example, `aws_autoscaling_schedule.scale_out_during_business_hours` references `module.webserver_cluster.asg_name` and sits directly in `prod/main.tf`.
</details>

<details>
<summary>9. In a Git module source string (`git::https://git.example.com/platform/terraform-modules.git//gke-gpu-pool?ref=v2.3.1`), what do `//` and `?ref=` do (*Terraform: Up and Running* Chapter 4)?</summary>

- **The double slash `//`:** It separates the Git repository URL, `https://git.example.com/platform/terraform-modules.git`, from the subdirectory inside that repository, `gke-gpu-pool`.
- **`?ref=v2.3.1`:** It checks out that exact Git tag or commit SHA. Never use `?ref=main` in production. Any commit merged to `main` would silently change the next `terraform plan` in production without a version bump pull request. In a monorepo with several modules, path-prefixed Git tags, such as `?ref=gke-gpu-pool/v2.3.1`, pin each module separately.
</details>

<details>
<summary>10. How do you promote a module upgrade from `v0.0.1` to `v0.0.2` across environments (*Terraform: Up and Running* Chapter 4)?</summary>

1. Tag and release the module update as **`v0.0.2`** with `git tag -a "v0.0.2" -m "..." && git push --follow-tags`.
2. In **`stage/`**, change `?ref=v0.0.1` to **`?ref=v0.0.2`**. Run `terraform init` and `terraform plan`, and check for unintended resource replacements (`-/+`). Then apply to staging and run smoke or integration tests.
3. **`prod/`** stays pinned on `?ref=v0.0.1` the whole time. It changes only when you open and approve a separate pull request that bumps it to `?ref=v0.0.2`.
</details>

<details>
<summary>11. What happens when a module author renames a resource inside a module, and how do `moved {}` blocks inside the module prevent consumer outages?</summary>

Suppose a module author renames `resource "google_container_node_pool" "pool"` to `resource "google_container_node_pool" "this"` in `v2.0.0`. Every consumer that upgrades to `v2.0.0` then sees a plan to destroy its existing GPU node pool, `module.gpu_pool.google_container_node_pool.pool`, and create a new one. If the author adds this block to the module's `.tf` files:

```hcl
moved {
  from = google_container_node_pool.pool
  to   = google_container_node_pool.this
}
```

Terraform migrates every consumer's state address during `plan` and `apply`, with zero destruction.
</details>

<details>
<summary>12. What is Dependency Inversion in Terraform module composition?</summary>

A module does not need to call `data "google_compute_subnetwork"` by a hard-coded name, and it does not need to create its own network. It accepts `subnet_id = var.subnet_id` as a plain string input instead. The root module then wires it with `subnet_id = module.network.subnet_ids["compute"]`. That makes the dependency explicit in Terraform's dependency graph, or DAG. In unit tests, you can also pass a dummy value, such as `subnet_id = "sub-123"`, without needing a real VPC.
</details>

<details>
<summary>13. How does Data-Driven Module Composition (`yamldecode(file("gpu-pools.yaml"))` + `for_each`) simplify day-2 operations?</summary>

Store the node pool definitions in `gpu-pools.yaml`. A pool looks like `h100-train: { machine_type: a3-highgpu-8g, gpu_type: nvidia-h100-80gb, gpu_count: 8, min_nodes: 0, max_nodes: 32 }`. Then `module "gpu_pool"` loops over the file with `for_each = yamldecode(file("${path.module}/gpu-pools.yaml"))`. Adding a new GPU pool, or changing `max_nodes`, becomes a 4-line YAML change. JSON Schema and `terraform plan` validate that change, and you never touch the HCL logic.
</details>

<details>
<summary>14. Why should `for_each` with stable map keys (`h100-train`, `a100-infer`) always be preferred over `count` when instantiating modules or resources?</summary>

`count` identifies instances by a 0-based numeric list index, such as `module.gpu_pool[0]`, `module.gpu_pool[1]` and `module.gpu_pool[2]`. If you remove the first pool from a 3-element list, item `[1]` shifts to `[0]`, while item `[2]` shifts to `[1]`. Terraform then destroys or replaces every later pool in the list. `for_each` identifies each instance by an immutable string key, such as `module.gpu_pool["h100-train"]`. Removing one key affects only that pool.
</details>

<details>
<summary>15. Why must `for_each` keys never depend on values that are `(known after apply)`?</summary>

Terraform must know the exact set of `for_each` keys during the plan phase, so it can build the resource graph nodes, such as `module.gpu_pool["<key>"]`. If the keys come from an attribute that exists only after `apply`, such as a random ID or a cloud-assigned instance ID, `terraform plan` fails with `The "for_each" map includes keys derived from resource attributes that cannot be determined until apply`. You should derive the keys from static input variables or YAML keys. The map values can still reference computed resource attributes.
</details>

<details>
<summary>16. How does `terraform test` (`.tftest.hcl`, Terraform 1.6+/1.7+) test a module without creating cloud resources?</summary>

A `tests/validation.tftest.hcl` file defines `variables {}` and one or more **`run "<name>" {}`** blocks:
- When you set **`command = plan`**, the test runs a fast, local plan without cloud credentials or API calls. In Terraform 1.7+, add `mock_provider "google" {}` as well.
- **`assert { condition = ...; error_message = "..." }`** checks computed resource attributes, locals and outputs.
- **`expect_failures = [var.gpu_count]`** confirms that invalid inputs are rejected by `validation` or `precondition` blocks.
</details>

<details>
<summary>17. How do `examples/` directories inside a module repository serve a dual purpose?</summary>

Each subdirectory under `examples/`, such as `examples/basic/main.tf` and `examples/multi-pool/main.tf`, is a self-contained root module. It calls the module with `source = "../../"`. That gives you two things. Human readers get realistic usage to learn from. CI also treats each example as a test target. It runs `terraform init && terraform validate` on every example, and it can run `terraform test` or a Terratest apply-and-destroy in a sandbox account, so the documentation never drifts out of date.
</details>

<details>
<summary>18. What is a \"Facade Module\", and when should a platform team introduce one?</summary>

A **facade module**, such as `modules/ai-training-environment`, is a thin, high-level module. It composes several proven building-block modules, such as `network`, `checkpoint-bucket`, `gke-cluster` and `gke-gpu-pool`, into one golden-path call for product teams. Introduce a facade only after those building blocks have stabilized. Advanced consumers should still be able to compose the building blocks directly once they outgrow the facade.
</details>

<details>
<summary>19. Why shouldn't a module output an entire resource object (`output "node_pool" { value = google_container_node_pool.this }`) by default?</summary>

Exporting the whole resource object couples callers to the provider's internal schema, so a major provider upgrade can break them. It also fills `terraform plan` output with hundreds of attributes, and it can expose sensitive attributes by accident. Export explicit, curated outputs instead, such as `id`, `name`, `endpoint` and `service_account_email`. Those outputs form a stable contract.
</details>

<details>
<summary>20. What tools automate documentation, linting, and security scanning in a Terraform module CI pipeline?</summary>

1. `terraform fmt -check` and `terraform validate` check canonical formatting and schema validity.
2. `tflint`, with `tflint-ruleset-google` or `aws` rules, catches invalid machine types, deprecated arguments and unused declarations.
3. `checkov`, `trivy config` or `tfsec` are static security scanners. They flag public buckets, missing KMS encryption and overly permissive firewall rules.
4. `terraform-docs markdown table --output-file README.md --output-check .` verifies that the `Inputs` and `Outputs` tables in `README.md` match `variables.tf` and `outputs.tf`.
</details>

## 4.21 Terraform loops, conditionals, lifecycle and gotchas

### 1. count

Say you need a set of GPU nodes that are all alike, and the only thing that changes is how many you run. Each node in the set looks the same as its neighbors, so you only need a number to tell them apart. `count` is built for that case. It creates N instances of a resource or module, and each one is addressed by its index, as in `type.name[0]`. The index is simply the instance's position, starting from zero.

```hcl
variable "gpu_node_count" { type = number }

resource "google_compute_instance" "gpu" {
  count        = var.gpu_node_count
  name         = "gpu-${format("%02d", count.index)}"
  machine_type = "a2-highgpu-8g"
  # ...
}

output "gpu_ips" { value = google_compute_instance.gpu[*].network_interface[0].network_ip }
```

The `gpu_ips` output collects the address of every node with a splat. A splat, written `[*]`, reads the same attribute from every instance at once, so the output becomes one list. Read the output as "give me the address of every node." `count` is the simplest way to make N identical things. It also gives you an on/off switch through `count = var.enabled ? 1 : 0`. A count of 1 creates the object, and a count of 0 creates nothing.

The weakness is that identity is the index. When you remove an item from the middle of a list that drives `count`, every later item moves to a new index. Terraform then plans to destroy and recreate those items. Picture a list of three pools, with `h100-train` in the middle. Someone removes it, and `a100-infer` slides from index 2 down to index 1. Terraform sees a different name at index 1 and an instance that has vanished at index 2, so the pool that nobody touched gets rebuilt.

```hcl
variable "names" { default = ["a100-train", "h100-train", "a100-infer"] }
resource "some_pool" "p" {
  count = length(var.names)
  name  = var.names[count.index]       # remove "h100-train" => indices 1 and 2 change => pool a100-infer is replaced
}
```

The comment on the last line shows the result. Removing `h100-train` replaces `a100-infer`. Read it as a short walk-through. Terraform matches each instance to an index, not to a name. The name at index 1 changes, the instance at index 2 disappears, and the pool that survives is the one that gets rebuilt.

Two more limits apply. `count` cannot loop over inline blocks, which is the job of `dynamic`. It also cannot make a single resource conditional per key. When an instance may not exist, guard the reference with `one(resource.x[*].id)` or `try(resource.x[0].id, null)`. Think of `one()` as a safe way to say "zero or one," so the output is null instead of an error when the object is absent.

A rule of thumb helps here. If you would never tell two instances apart, `count` fits. Interchangeable nodes are a good example. If each instance has a name you care about, use `for_each` with stable keys instead.

### 2. for_each

Suppose your platform has two node pools, `h100-train` and `l4-infer`, and one day you remove `l4-infer`. With `for_each`, that removal touches only that pool. `for_each` takes a map or a set of strings and creates one instance per element. Each instance is addressed by its key, as in `type.name["key"]`. Inside the block, `each.key` and `each.value` are available. Think of the key as a name tag on a locker. Removing the locker tagged `l4-infer` leaves every other locker where it was.

```hcl
variable "pools" {
  type = map(object({
    machine_type = string
    gpu_count    = number
    max_nodes    = number
  }))
  default = {
    h100-train = { machine_type = "a3-highgpu-8g", gpu_count = 8, max_nodes = 16 }
    l4-infer   = { machine_type = "g2-standard-24", gpu_count = 2, max_nodes = 8 }
  }
}

resource "google_container_node_pool" "gpu" {
  for_each = var.pools
  name     = each.key
  cluster  = google_container_cluster.main.name
  autoscaling { max_node_count = each.value.max_nodes }
  node_config { machine_type = each.value.machine_type }
}
```

Removing `l4-infer` from the map destroys only that pool. Adding a key adds only that pool. Step through what the plan does. It compares the keys in the state with the keys in your code. It finds `l4-infer` missing, so it plans one destroy. It finds `h100-train` still present with the same value, so it plans no change to it. The identity is the key, not the position, so the rest of the fleet stays untouched. This is the default choice for a collection of distinct things.

A few rules apply. `for_each` accepts a map or a `set(string)`. To use a list, convert it with `toset(list)`, which requires unique strings. Think of the list as a rough draft, because `toset` drops the order and removes duplicates. You can also build a map with a `for` expression, such as `{ for p in var.pool_list : p.name => p }`.

Keys must be known at plan time. Picture a key that comes from an IP address the cloud assigns only after apply. At plan time Terraform cannot know that address, so it cannot name the instances yet. `for_each = toset(aws_instance.x[*].id)` fails when the IDs are unknown until apply. The error reads "The for_each map includes keys derived from resource attributes that cannot be determined until apply". Derive keys from static inputs, such as names, and let the values, which may be unknown, sit in the map values.

`count` and `for_each` cannot be used together on the same resource. Sensitive values cannot be used as `for_each` keys either. To remove one `for_each` instance, you delete its key.

You can also chain loops by transforming the data first. Read the example below from the inside out. `setproduct` builds every pair of a team and a port. The `for` expression turns each pair into one map entry with a readable key, and `for_each` then creates one rule per entry. The `flatten` and `setproduct` functions are the building blocks for this kind of pairing. The result is one firewall rule per team and port.

```hcl
locals {
  # one firewall rule per (team, port)
  rules = {
    for pair in setproduct(keys(var.teams), var.ports) :
    "${pair[0]}-${pair[1]}" => { team = pair[0], port = pair[1] }
  }
}
resource "google_compute_firewall" "team" {
  for_each = local.rules
  name     = "allow-${each.key}"
  # ...
}
```

Use `for_each` whenever the items are distinct, and derive their keys from names rather than from IDs that exist only after apply. Pick the key first, and the loop follows from it.

### 3. for expressions and splats

Picture a status script that needs one flat list of IP addresses, but your resources hold those addresses inside nested objects. You often need to reshape data like that before you can use it. A `for` expression takes a list or a map and builds a new value from it. Think of it as a loop that produces a value instead of resources. It builds values only and does not create resources.

```hcl
locals {
  upper_names   = [for n in var.names : upper(n)]                         # list -> list
  name_to_gpus  = { for k, v in var.pools : k => v.gpu_count }            # map -> map
  big_pools     = { for k, v in var.pools : k => v if v.gpu_count >= 8 }  # filter
  ip_list       = [for i in google_compute_instance.gpu : i.network_interface[0].network_ip]
  grouped       = { for p in var.pool_list : p.region => p.name... }       # "..." groups values into lists per key
  total_gpus    = sum([for p in values(var.pools) : p.gpu_count * p.max_nodes])
}
```

Walk through the lines in order. Each line turns one shape into another. The first changes each name to uppercase and keeps the result a list. The second keeps the map shape and swaps each pool for its GPU count. The third filters a map, so only pools with at least 8 GPUs survive. The `...` in the `grouped` line gathers the values that share a key into a list. The last line multiplies each pool's GPU count by its maximum nodes, then adds the totals together.

A splat, written `resource.name[*].attr`, is shorthand for a `for` expression over a list of instances. For a map, write `values(resource.name)[*].attr` instead. Five functions cover most reshaping needs: `flatten`, `merge`, `zipmap`, `lookup` and `concat`. Others, such as `setunion`, `distinct`, `compact`, `slice`, `range`, `chunklist` and `try`, handle the rest. Test an expression with `terraform console` before you put it in a configuration. Think of the console as a scratch pad. It shows the value an expression produces without touching any resource, so a wrong guess costs you nothing.

### 4. dynamic blocks

Picture a security group that needs many ingress rules. Writing each one as its own block means a copy-paste for every new rule. A `dynamic` block generates repeated *nested blocks* inside a resource instead.

```hcl
resource "aws_security_group" "cluster" {
  name   = "${local.name}-cluster"
  vpc_id = var.vpc_id

  dynamic "ingress" {
    for_each = var.ingress_rules                     # map or list of objects
    content {
      from_port   = ingress.value.from
      to_port     = ingress.value.to
      protocol    = ingress.value.protocol
      cidr_blocks = ingress.value.cidrs
      description = ingress.key
    }
  }

  ingress {                                          # EFA requires all traffic allowed within the group itself
    from_port = 0
    to_port   = 0
    protocol  = "-1"
    self      = true
  }
}
```

The `dynamic "ingress"` block writes one `ingress` block for each entry in `var.ingress_rules`. Walk through what Terraform produces. It reads the collection, creates one `ingress` block per entry, and fills each block from `ingress.value`. The `description` line uses `ingress.key`, so the map key doubles as a label. The second `ingress` block is fixed, and it allows all traffic inside the group, which EFA requires. Because it sits outside the loop, it appears exactly once.

Typical targets for dynamic blocks are firewall `allow` rules, labels written as blocks, `taint` blocks and disks. Use them sparingly, because they hurt readability. A reader has to mentally expand the loop before they can see the rules. Some resources manage rules as separate resources, such as `aws_security_group_rule` and `aws_vpc_security_group_ingress_rule`. Mixing inline blocks with separate rule resources for the same group causes perpetual fights. Here is the fight in plain steps. The inline block says the group owns its rules. The separate rule adds one more. The next plan sees a rule it did not write, removes it, and the cycle repeats. So choose one approach and keep to it. A simple habit helps here. Use separate rule resources for a group that several teams extend, and reserve inline blocks for a group that one module fully owns, so nobody else adds a rule behind its back.

### 5. Conditionals

Picture a team that wants large GPU instances in production and small ones in development, and wants a dashboard only where someone asked for one. HCL has no `if` statement, so every choice happens inside an expression. A ternary picks one of two values. It reads as `condition ? yes : no`. `count` and `for_each` can switch a whole resource on or off. The code below shows the common patterns.

```hcl
# Ternary
instance_type = var.env == "prod" ? "p5.48xlarge" : "g5.xlarge"

# Optional resource
resource "aws_cloudwatch_dashboard" "gpu" {
  count          = var.enable_dashboard ? 1 : 0
  dashboard_name = "${local.name}-gpu"
  dashboard_body = file("${path.module}/dashboard.json")
}
output "dashboard_name" { value = one(aws_cloudwatch_dashboard.gpu[*].dashboard_name) }   # null if absent

# Optional per-key resource via filtered map
resource "aws_ebs_volume" "scratch" {
  for_each = { for k, n in var.nodes : k => n if n.scratch_gb > 0 }
  size     = each.value.scratch_gb
  # ...
}

# Optional block
dynamic "kms_key" {
  for_each = var.kms_key_arn == null ? [] : [var.kms_key_arn]
  content { arn = kms_key.value }
}

# Defaults and null handling
name = coalesce(var.name_override, "${local.name}-default")
size = try(var.disk.size, 100)
```

Read each example with two questions in mind. What value does this produce when the switch is off? What does the output show when the resource is missing? The ternary chooses an instance type by environment. The dashboard is created only when `enable_dashboard` is true, and `one` returns null when it is absent. The scratch volumes are filtered per node, so a node with no scratch disk never gets a volume. The `kms_key` block gets an empty list when no key is set, which means zero blocks. The last two lines supply defaults with `coalesce` and `try`. `coalesce` takes the first value that is not null, and `try` falls back when an expression would fail.

Keep a few caveats in mind. Both branches of a ternary must have the same type, so use `tolist`, `tomap` or `null` consistently. Conditionals are evaluated at plan time. Think of a plan as a dry run that can only use what it already knows. Inside `count` or `for_each`, a conditional cannot depend on values known only after apply, and Terraform reports "count value depends on resource attributes that cannot be determined until apply". Pass booleans or other known inputs, not resource attributes.

Watch out for the **if/else `[0]` index trap** described in *Terraform: Up and Running*, Chapter 5. Here is the trap in plain steps. The two counts are opposites, so for any input exactly one of the two lists is empty. An output that reads index zero from the empty list then breaks. Suppose you create `aws_iam_user_policy_attachment.neo_cloudwatch_full_access` with `count = var.give_neo_cloudwatch_full_access ? 1 : 0`. You also create `aws_iam_user_policy_attachment.neo_cloudwatch_read_only` with `count = var.give_neo_cloudwatch_full_access ? 0 : 1`. A ternary output that reads `...full_access[0].policy_arn` in one branch and `...read_only[0].policy_arn` in the other fails. Terraform evaluates both branches, and one of those lists is empty, so the error is `index 0 out of range for list of length 0`. The fix is to combine their splat lists with **`one(concat(aws_iam_user_policy_attachment.neo_cloudwatch_full_access[*].policy_arn, aws_iam_user_policy_attachment.neo_cloudwatch_read_only[*].policy_arn))`** (tested in `code/part04/terraform_loops_lifecycle_lab.py`).

Each boolean toggle multiplies the test cases. Two toggles give four combinations to test, and ten toggles give more combinations than any team can test by hand. A reviewer faces the same problem, because each new toggle doubles the number of paths they must reason about. That is why prefer composition over toggles in shared modules, see 4.20. Remember that conditional logic in HCL lives at the expression level only. When you are unsure whether a condition will work, test it in `terraform console` first, the same way you would test an expression in Section 3.

### 6. The lifecycle block

Picture a login node that must stay reachable during a maintenance window, and a database that must never be destroyed by accident. Those two needs call for different settings. Some resources must never be destroyed by accident, and others should be replaced without any downtime. The `lifecycle` block lets you say which is which, inside the resource itself. The example below sets each lifecycle argument once.

```hcl
resource "aws_instance" "login" {
  # ...
  lifecycle {
    create_before_destroy = true
    prevent_destroy       = false
    ignore_changes        = [tags["last_patched"], user_data]
    replace_triggered_by  = [aws_launch_template.gpu.latest_version]
    precondition {
      condition     = data.aws_ec2_instance_type.selected.default_vcpus >= 16
      error_message = "Login nodes need at least 16 vCPUs."
    }
    postcondition {
      condition     = self.public_ip == ""
      error_message = "Login nodes must not have public IPs."
    }
  }
}
```

Walk through the block from top to bottom. The login node creates its replacement before destroying the old one. It ignores changes to tags and user data, so a controller that rewrites a tag does not trigger a rebuild. It is replaced when the launch template version changes. The precondition checks the vCPU count before creation, so a bad instance type stops the plan early. The postcondition checks the public IP after it, so a node that comes up with a public address fails the run. The table below explains what each setting does and where it fits.

| Setting | Effect | Use |
|---|---|---|
| `create_before_destroy = true` | Create the replacement first, then destroy the old one | Zero-downtime replacement (launch templates, load-balanced instances, certificates); requires unique names or `name_prefix`/random suffix to avoid collisions; propagates to dependencies |
| `prevent_destroy = true` | Any plan that would destroy the resource errors | Checkpoint buckets, databases, state buckets, KMS keys; not a security control (removing the argument allows destroy) and it does not stop `terraform destroy` of the whole config from erroring only for that resource |
| `ignore_changes = [attrs]` or `all` | Changes to these attributes in the real world (or config) do not trigger updates | Fields managed elsewhere: autoscaler `desired_size`, tags added by controllers, rotating passwords; avoid `all` (hides drift) |
| `replace_triggered_by = [refs]` | Replace this resource when referenced resources/attributes change | Force instance replacement when a template/image changes without editing the instance |
| `precondition` | Validates assumptions before evaluating/creating (input/data sanity) | Check data source results, cross-variable constraints |
| `postcondition` | Validates the created object's attributes (`self`) | Assert provider returned expected values (encryption on, no public IP) |
| `ignore_changes` with `moved`/`removed` | See 4.19 | Refactors |

Read the `prevent_destroy` row twice. Think of it as a lock on a drawer that anyone can open by first taking the lock off. The protection lasts only while the argument stays in the code, so it is not a security control. Deleting the argument allows the destroy. Set `prevent_destroy` on resources you cannot rebuild, and use `create_before_destroy` for resources you can replace without downtime.

Several related constructs sit beside the lifecycle block. Think of a `check` block as a smoke alarm rather than a fire door. It gives non-blocking assertions with scoped data sources, which suits health checks of the deployed system. `terraform_data` with `triggers_replace` is the modern `null_resource`, and the `-replace` flag handles an ad-hoc replacement. `depends_on` handles hidden ordering, but use it sparingly. It makes modules less parallel and sometimes defers data sources to apply time.

### 7. Zero-downtime and rolling patterns

Suppose a fleet of GPU nodes needs a new image, and the jobs running on it cannot stop. Terraform can replace resources, but it does not orchestrate rolling restarts across a fleet. It treats each resource as a separate change, so it has no idea that node 4 is busy with a job that started an hour ago. You need a pattern that hands the orchestration to a system built for it.

Five patterns cover most cases.

1. Instance group and node-pool update policies let the platform roll the nodes. Terraform changes the template, and the platform replaces instances gradually. Examples include the GCE managed instance group `update_policy` with `max_surge` and `max_unavailable`, GKE node pool upgrade settings, the EKS managed node group `update_config`, and the AWS ASG `instance_refresh`.
2. Blue/green with `create_before_destroy` creates a new node pool or launch template version with a unique suffix. You then shift traffic or workloads by cordoning and draining the old nodes, and finally destroy the old ones. A CI job or a controller can script this. For Slurm clusters, you add new nodes, drain the old ones through Slurm (4.17), and then remove them.
3. Immutable images work well here. A new image ID triggers a new launch template version. Pair it with `replace_triggered_by` or an ASG refresh, and build the images through an image pipeline (4.2).
4. A Terraform-driven canary uses a variable such as `canary_count` for the new template version. You apply, validate the result (4.2), and then set the count to the full size.
5. Avoid changing stateful nodes in place, such as upgrading a kernel or driver through `remote-exec`. Replace the nodes from an image, or use Ansible with drain workflows (4.17).

Create-before-destroy has its own gotchas. Think of a name as a parking space. Two cars cannot take the same space, so the new resource needs its own spot. Resources with unique naming constraints, such as security groups, node pool names and IAM roles, collide unless the names include a random suffix. The suffix comes from `name_prefix` or `random_id`. Some resources cannot coexist, such as a static IP attached to two instances. Capacity-limited GPUs may not be available for the old and new nodes at the same time, so destroy-first with disruption may be your only option, and you should plan for it with drains.

Before you choose a rolling pattern, check whether your platform can drain and replace nodes on its own. If it can, let it do the rolling work, and let Terraform describe the desired end state.

### 8. Gotchas and sharp edges

Picture a Friday afternoon when a plan fails with an error you have never seen before. The error is rarely random, and it is rarely the first time someone has hit it. Most Terraform failures you will see come from a short list of traps. Each item below names the trap, what it looks like and how you get out of it.

Read the table as a checklist of symptoms. Find the symptom you see in the first column, then follow the way out in the last column.

| Trap | What happens | Way out |
|---|---|---|
| Index shifting with `count` over lists (section 1) | Removing one item moves every later item | Prefer `for_each` with keys |
| Unknown values in `count` or `for_each` | The plan breaks, because the arguments must be known at plan time | Derive them from static data, split the configuration into layers so the network applies first, or use a two-phase apply with `-target` as a last resort |
| Dependency cycles | A references B and B references A, as with security group rules that reference each other | Use separate rule resources, `self` references or a different layout |
| "Provider produced inconsistent result after apply" | Usually a provider bug or eventual consistency | Rerun the apply, report the bug upstream and pin the provider version |
| Eventual consistency with IAM | Roles and policies take seconds to propagate, so resources fail with "invalid principal" | Add `depends_on` on the policy attachment, configure provider retries, or use a `time_sleep` resource as a last resort |
| Perpetual diffs | The provider normalises an attribute, such as its case, ordering or defaults, so it differs from your config | Use the normalised form, add `ignore_changes`, or fix the provider version. Watch the ordering of lists versus sets |
| Renaming | Many `name` attributes are immutable, so a rename forces replacement | Check the docs and the plan first, and use `name_prefix` with `create_before_destroy` |
| Large plans | API rate limits | Split the state (4.19), lower `-parallelism`, tune provider retries, and avoid refreshing thousands of resources in every pull request |
| Secrets in plans and state (4.22) | `sensitive` only hides them in the output and does not protect the state | See 4.22 |
| `depends_on` on a module | Every data source inside it is deferred to apply time, which produces noisy diffs | Pass outputs as inputs, so the dependency is implicit |
| Provisioners and `local-exec` | They sit outside the model, and a failure taints the resource | Avoid them |
| Function limits | There are no loops except `for`, and there are no user functions. `timestamp()` and `uuid()` change on every plan | Use `random_*` or `time_static` instead |
| Type inference | `tolist` on a set sorts it, a list of mixed types becomes a tuple, and an empty list is not null | Declare explicit types |
| A large `for_each` over modules or resources | Planning slows down | Split it by ownership |
| Providers for several regions or accounts | Provider configuration cannot change per `for_each` instance | Repeat the module calls or use separate stacks (4.22) |
| Provider upgrades | New defaults can appear | Review the plan after `init -upgrade` |
| `prevent_destroy` | A destroy fails, but the plan fails before any change is made, which is the safe outcome | Set `force_destroy` deliberately to false for data stores, such as buckets with objects |
| Moving between `count` and `for_each` | The addresses change | Use `moved` blocks, such as `from = x[0]` and `to = x["name"]` |
| Data source list order | The order of elements can change between runs | Sort the list first, with `sort` or `sort by key` |
| Non-deterministic data, such as the latest AMI | Unplanned replacements | Pin image IDs or families on purpose, and update them through pull requests |

### 11. Common mistakes

Most of these mistakes look harmless in a small configuration. Picture a configuration that worked fine for two teams, then grew to twelve. Each mistake below becomes expensive once the fleet grows. Check your own code against this list before you review a plan.

- Using `count` with a list of distinct items, then deleting an item from the middle.
- Making `for_each` keys depend on values that exist only at apply time.
- Toggling features with booleans in every module, which leads to enormous variable matrices.
- Overusing `ignore_changes = all`, treating `prevent_destroy` as a security control, or using `-target` as a normal workflow.
- Mixing inline rule blocks and standalone rule resources for the same parent.
- Assuming `create_before_destroy` works without unique names or spare capacity.
- Treating `terraform apply` as the orchestrator of a rolling fleet update.
- Using volatile functions, such as `timestamp` or `uuid`, in resource arguments.
- Skipping the plan review for replacements after a provider or module upgrade.

Most of these mistakes survive because a plan looks ordinary at a glance. When you review a plan, search it for the words `destroy` and `must be replaced` first, then ask why each one is there. A short check like that catches the index shift and the unexpected rebuild before they reach production.

### 12. Interview angles

Interviewers often start with a question like the ones below. A good answer shows you know the trade-off behind it, not just the syntax. Imagine a whiteboard, a marker, and an interviewer who asks you to explain what would happen to the plan. Use these questions to test yourself after you read the chapter.

- "`count` versus `for_each`: when and why? What happens when you remove an item from the middle?"
- "What does `create_before_destroy` do and what breaks?"
- "How do you stop someone from accidentally destroying a checkpoint bucket?" Your answer can cover `prevent_destroy`, deletion protection, IAM and policy.
- "Why can't `for_each` use apply-time values? How do you work around it?"
- "How do you handle fields modified outside Terraform, e.g. autoscaler node counts?" The answer is `ignore_changes`.
- "How do you do rolling updates of GPU nodes with Terraform?" Delegate the work to the platform update policy and drain the nodes.
- "What are the main reasons a plan shows unexpected diffs?"
- "Explain dynamic blocks and when not to use them."

### Checkpoint questions (20)

<details>
<summary>1. In *Terraform: Up and Running* Chapter 5, what are the four looping constructs in HCL, and what does each produce?</summary>

1. **`count = N`** loops over a whole **resource or module**. It creates a list of instances indexed `0..N-1` (`aws_iam_user.example[0]`).
2. **`for_each = <map_or_set>`** loops over a whole **resource, module, or `dynamic` inline block**. It creates a map of instances keyed by string (`aws_iam_user.example["neo"]`).
3. A **`for` expression**, written `[for ...]` or `{for ...}`, transforms a collection into a **new list or map value** (`[for n in var.names : upper(n)]`).
4. A **string directive**, `%{ for i, x in xs }...%{ endfor }`, loops **inside a string or heredoc template**. It builds one formatted string (`"neo, trinity, morpheus"`).
</details>

<details>
<summary>2. Walk through what happens in `terraform plan` when you remove `"trinity"` from `user_names = ["neo", "trinity", "morpheus"]` under `count` versus `for_each`, as covered in *Terraform: Up and Running*, Chapter 5.</summary>

- **With `count = length(var.user_names)`:** State starts with `[0] = "neo"`, `[1] = "trinity"` and `[2] = "morpheus"`. Removing `"trinity"` leaves `["neo", "morpheus"]`, so `[1]` becomes `"morpheus"`. Terraform sees **`[1]` changing from `"trinity"` to `"morpheus"`**, and it updates or replaces `[1]`. It also sees **`[2]` ("morpheus") being destroyed**. That can corrupt or interrupt `"morpheus"`, even though you only meant to delete `"trinity"`.
- **With `for_each = toset(var.user_names)`:** State holds `["neo"]`, `["trinity"]` and `["morpheus"]`. Removing `"trinity"` plans **`Plan: 0 to add, 0 to change, 1 to destroy`**. Only `aws_iam_user.example["trinity"]` is destroyed, and `"morpheus"` stays completely untouched.
</details>

<details>
<summary>3. How do you migrate an existing resource from `count` (`[0]`, `[1]`) to `for_each` (`["neo"]`, `["morpheus"]`) without destroying and recreating the objects?</summary>

Change the resource from `count` to `for_each`, and add declarative **`moved {}`** blocks. Each block maps one numeric index to its new string key:
```hcl
moved {
  from = aws_iam_user.example[0]
  to   = aws_iam_user.example["neo"]
}
moved {
  from = aws_iam_user.example[1]
  to   = aws_iam_user.example["morpheus"]
}
```
After that, `terraform plan` shows `2 moved, 0 to add, 0 to change, 0 to destroy`.
</details>

<details>
<summary>4. How do you extract a list of attribute values (`arn` or `id`) from a resource using `count` versus a resource using `for_each`, in *Terraform: Up and Running*, Chapter 5?</summary>

- **Resource with `count`** is stored as a list of instances. Use the splat operator directly: **`aws_iam_user.example[*].arn`**.
- **Resource with `for_each`** is stored as a map of instances keyed by string. The splat does *not* work on a map. Wrap the map in **`values(...)`** first: **`values(aws_iam_user.example)[*].arn`**. A `for` expression, `[for u in aws_iam_user.example : u.arn]`, also works.
</details>

<details>
<summary>5. How do you loop over a two-level nested structure (such as `teams` each containing a list of `namespaces`) with `for_each`?</summary>

`for_each` accepts only a one-dimensional `map` or `set(string)`. So flatten the hierarchy in `locals` into one map with composite `"team/ns"` keys. Use **`merge([for ... : { for ... }]...)`**, and note the `...` expansion after the list argument to `merge()`. **`setproduct()`** is another option:
```hcl
locals {
  team_namespaces = merge([
    for team, cfg in var.teams : {
      for ns in cfg.namespaces : "${team}/${ns}" => { team = team, ns = ns, quota = cfg.gpu_quota }
    }
  ]...)
}
```
</details>

<details>
<summary>6. What does the ellipsis `...` do inside a `for` map expression (`{ for p in var.pool_list : p.region => p.name... }`)?</summary>

A `for` expression that builds a map fails when two elements produce the same key. Adding **`...` (grouping mode)** after the value, as in `p.region => p.name...`, tells Terraform to group all values that share a key into a list. The result looks like `{"us-central1" = ["pool-a", "pool-b"], "europe-west4" = ["pool-c"]}`.
</details>

<details>
<summary>7. How do `dynamic` blocks work, and why does `aws_security_group` for an EFA / GPUDirect cluster include an `ingress` rule with `self = true`?</summary>

A `dynamic "<block_name>"` block loops over `for_each = <collection>` and renders `content { ... }`. Inside it, you use `<block_name>.key` and `<block_name>.value`. Together they generate repeated nested blocks inside a resource. On AWS GPU clusters that use Elastic Fabric Adapter (**EFA**) or multi-node NCCL over TCP or RDMA, every node must accept all ports and protocols from every other node in the **same security group**. The rule `ingress { from_port = 0; to_port = 0; protocol = "-1"; self = true }` expresses exactly that.
</details>

<details>
<summary>8. In *Terraform: Up and Running*, Chapter 5, how do you write an if/else conditional across two resources using `count`, and why should you use `one(concat(...))` for the output?</summary>

To attach either `cloudwatch_full_access` or `cloudwatch_read_only` based on `var.give_neo_cloudwatch_full_access`, set two counts. Set `count = var.give_neo_cloudwatch_full_access ? 1 : 0` on `neo_cloudwatch_full_access`. Set `count = var.give_neo_cloudwatch_full_access ? 0 : 1` on `neo_cloudwatch_read_only`.

If an output reads `...full_access[0].policy_arn` or `...read_only[0].policy_arn` from a zero-length list, it can fail or be fragile. Use **`one(concat(aws_iam_user_policy_attachment.neo_cloudwatch_full_access[*].policy_arn, aws_iam_user_policy_attachment.neo_cloudwatch_read_only[*].policy_arn))`** instead. The `concat` joins the two splat lists, where one has 1 element and the other has 0. The `one()` function returns that single element, or `null` if both are empty.
</details>

<details>
<summary>9. How do you make an entire resource optional per key without using `count`, and how do you make a nested block optional?</summary>

- **Optional per-key resource:** filter the `for_each` map with an `if` clause inside a `for` expression, as in `for_each = { for k, n in var.nodes : k => n if n.scratch_gb > 0 }`.
- **Optional nested block (for example, `encryption` only when `var.kms_key_id != null`):** use a `dynamic` block whose `for_each` evaluates either to an empty list `[]`, which gives zero blocks, or to a one-element list `[var.kms_key_id]`. The code is `dynamic "encryption" { for_each = var.kms_key_id == null ? [] : [var.kms_key_id]; content { default_kms_key_name = encryption.value } }`.
</details>

<details>
<summary>10. What happens if the two branches of a ternary expression (`cond ? a : b`) have different types?</summary>

Terraform requires both branches of a ternary to resolve to the **exact same type**. If one branch is a `tuple`, such as `["a", "b"]`, and the other is a `list(string)` or `set(string)`, Terraform fails with `Inconsistent conditional result types`. Wrap the branches in explicit conversion functions, such as **`tolist(...)`**, **`tomap(...)`** or **`tostring(...)`**, so both sides match.
</details>

<details>
<summary>11. Summarize the five settings supported inside a resource `lifecycle {}` block.</summary>

1. **`create_before_destroy = true`** creates the replacement before it destroys the old resource (`+/-`).
2. **`prevent_destroy = true`** stops `terraform plan` or `apply` with an error if a change would destroy the resource.
3. **`ignore_changes = [attr1, attr2]`** ignores real-world or config differences on the listed attributes, such as a `node_count` managed by an autoscaler.
4. **`replace_triggered_by = [resource.addr.attr]`** forces replacement whenever the referenced resource or attribute changes.
5. **`precondition {}` and `postcondition {}`** run custom validation before or after the operation, as in `self.public_ip == ""`.
</details>

<details>
<summary>12. Why is `prevent_destroy = true` NOT a complete protection against resource deletion on its own?</summary>

There are two reasons. First, if someone deletes the whole resource block from the `.tf` file, or comments it out, the `lifecycle { prevent_destroy = true }` block goes with it. Then `terraform plan` will happily plan to destroy the resource. Second, it does not stop an admin from deleting the bucket or database in the cloud console or the CLI.

So combine `prevent_destroy = true` with cloud-side deletion protection. Examples are `deletion_protection = true` on RDS, GKE or instances, and object lock or retention on buckets. Add OPA or Conftest CI policy checks that block `-` actions on `Mission-Critical` resources (chapter 4.2), and use least-privilege IAM.
</details>

<details>
<summary>13. What are the three gotchas when enabling `create_before_destroy = true` on a resource?</summary>

1. **Name collisions:** A fixed unique name, such as `name = "prod-gpu-pool"`, makes the cloud API reject the new resource with `AlreadyExists`, because the old one still exists. Use **`name_prefix`**, or add a `random_id` or template hash suffix, so the old and new resources can coexist.
2. **Upward propagation:** Terraform applies `create_before_destroy = true` to dependent resources in the chain automatically. That can change the order of operations unexpectedly when a dependency cannot coexist.
3. **GPU quota and capacity:** Creating 32 new H100 nodes before terminating the 32 old ones temporarily needs **64 H100 nodes of quota and physical capacity**.
</details>

<details>
<summary>14. In *Terraform: Up and Running*, Chapter 5, why is AWS Auto Scaling Group `instance_refresh` (or GKE `update_policy`) preferred over `create_before_destroy` on the ASG itself?</summary>

The first approach in *Terraform: Up and Running*, Chapter 5, interpolated the launch configuration name into the ASG name, as in `name = "${var.cluster_name}-${aws_launch_configuration.example.name}"`. It used `create_before_destroy = true` with `min_elb_capacity` for zero-downtime updates. The cost was high. Every deploy replaced the entire ASG, which broke attached `aws_autoscaling_schedule` resources. It also reset the fleet size to `min_size` if an autoscaler had scaled it up.

Native **`instance_refresh { strategy = "Rolling"; preferences { min_healthy_percentage = 50 } }`**, or the GKE `google_container_node_pool` `management` and `upgrade_settings` settings, keeps the ASG or node-pool object stable. The cloud platform then rolls the nodes in batches.
</details>

<details>
<summary>15. How do `terraform_data` and `replace_triggered_by` replace the legacy `null_resource`?</summary>

Built into Terraform 1.4 and later, without any external provider plugin, **`resource "terraform_data" "ver" { input = var.driver_version }`** stores arbitrary values in state (`output`) and supports `triggers_replace = [...]`. Other resources can reference `lifecycle { replace_triggered_by = [terraform_data.ver] }`, which forces a clean replacement whenever `var.driver_version` changes.
</details>

<details>
<summary>16. What is a `check` block (Terraform 1.5+), and how does it differ from a `postcondition`?</summary>

- **`lifecycle { postcondition {} }`** runs during plan or apply of one specific resource. If it fails, it stops `terraform apply` immediately and marks the run as failed, which blocks any downstream resources.
- **`check "<name>" { data "..." { ... } assert { condition = ...; error_message = "..." } }`** is a top-level assertion that runs after apply. It has its own scoped data source, such as an HTTP health endpoint or a certificate expiry check. It emits a warning without halting or failing `apply`, which makes it a good fit for continuous health and drift monitoring.
</details>

<details>
<summary>17. Why does putting `depends_on = [module.network]` on a `module` block cause noisy plans on every run?</summary>

When you put `depends_on` on an entire `module` block, Terraform assumes conservatively that every data source inside that module cannot be read until the dependency finishes applying. During `terraform plan`, those data sources are deferred to apply, shown as `<= read` or `(known after apply)`. Every resource that uses them then shows noisy `(known after apply)` diffs on every plan. Prefer implicit dependencies instead, by passing `module.network.vpc_id` as an input variable.
</details>

<details>
<summary>18. How do you break a Dependency Cycle (`Error: Cycle: aws_security_group.a, aws_security_group.b`) between two security groups that need to allow traffic from each other?</summary>

Suppose `aws_security_group.a` has an inline `ingress` block that references `aws_security_group.b.id`. Suppose `aws_security_group.b` has an inline `ingress` block that references `aws_security_group.a.id`. Then neither group can be created first, and you get `Error: Cycle`. To break the cycle, create both `aws_security_group.a` and `aws_security_group.b` with no inline rules. Then create standalone **`aws_vpc_security_group_ingress_rule`** resources, or `aws_security_group_rule` resources, that reference `a.id` and `b.id`. They come after both empty groups exist.
</details>

<details>
<summary>19. What causes \"Eventual Consistency\" errors (`InvalidPrincipalNotFound` or `does not exist`) right after creating an IAM Service Account or Role in Terraform, and how do you handle it?</summary>

Cloud IAM systems such as AWS IAM and GCP IAM replicate globally, so they are eventually consistent. When `google_service_account.train` or `aws_iam_role.eks` returns `200 OK`, regional compute or storage APIs can take 5–15 seconds to recognize the new principal. Two fixes help:
1. Add proper dependency edges, such as `depends_on = [aws_iam_role_policy_attachment.eks]`, so consumers wait for the policy attachments and not just the bare role.
2. Rely on the provider's built-in IAM propagation retries. If the provider has none, insert a **`time_sleep` (`create_duration = "15s"`)** resource between the IAM resource and the regional resource.
</details>

<details>
<summary>20. Why do functions like `timestamp()` and `uuid()` break Terraform idempotency, and what should you use instead?</summary>

`timestamp()` and `uuid()` return a brand-new string on every `terraform plan`. Any resource attribute or tag that calls them therefore shows a diff (`~` or `-/+`) on every run. Use these instead:
- For a persistent random UUID or suffix, use **`resource "random_uuid"`** or **`resource "random_id"`**. They generate the value once and store it in `terraform.tfstate`.
- For a timestamp tag set only at creation, use **`resource "time_static"`** from the `hashicorp/time` provider. Or add the tag key to **`lifecycle { ignore_changes = [tags["created_at"]] }`**.
</details>

## 4.22 Terraform secrets and multiple providers

### 1. Where secrets leak

Before you can protect a secret, you need to know every place it can land. In Terraform that list is longer than most people expect. Think of a secret as water. It does not stay in the glass you poured it into. It runs down every channel that connects to that glass, and each channel needs its own cover. The diagram below traces those channels.

Start with the state file, since many of these paths run through it. Terraform keeps a record of every real thing it manages, and that record is the state. For each resource, the state holds every attribute value that the provider returns. That includes generated passwords and private keys, even when you never wrote them down yourself. So anyone who can read the state can read those secrets.

Here is a worked example. Suppose you create a `random_password` called `db` and feed it into an `aws_db_instance`. Terraform generates a random value, sends it to AWS, and records it in the state file. The `.tf` files contain only the word `random_password`, yet the JSON on disk contains the value itself.

Many people assume that `sensitive = true` fixes this. It does not. Setting `sensitive = true` only redacts the value in CLI display, so the plan output shows `(sensitive value)` instead of the text. The value is still in state and in plan files. Sensitivity also flows through expressions, but any output marked sensitive can still be read with `terraform output -json`. And `terraform_remote_state` consumers, which are other stacks that read your outputs, can read it from state.

Variables are the next path to watch. A value passed on the command line, such as `-var 'password=...'`, appears in shell history and in process lists. Anyone on the same machine who runs `ps` at the right moment can see it. A `.tfvars` file that holds secrets must never be committed. Provisioners and `local-exec` may also echo secrets to logs, because whatever the command prints ends up in the run output.

Plan files and logs are the last paths. A plan file made with `-out` contains the planned values, and teams often store it as a CI artefact so that the apply job can use the exact same plan. That artefact is a copy of your secrets. `TF_LOG` output records the API requests Terraform makes, and sometimes those requests carry credentials or tokens. Git history keeps secrets forever, even after you delete the line in a later commit (4.1).

Decide now who may read your state, because anyone who can read it can read its secrets. Write that answer down before you pick any of the strategies in the next section.

### 2. Strategies, from best to worst

A database that needs a password is a good test case. Imagine the mlflow metadata database that your experiment tracker depends on. It needs a master password, and somebody has to decide where that password lives. The seven strategies below run from best to worst, so work down the list until one fits your case. The first strategy that your provider and version support is usually the right one.

Strategy 1 is to avoid secrets altogether. Prefer identity-based access, such as IAM roles, workload identity, managed identities, IAM database authentication, IRSA and Kubernetes service accounts, over passwords and keys. A password is a thing that can be copied. An identity is a thing that the platform checks at the moment of access. Many cases that seem to need a password can be replaced by a role bound to the workload, so the workload never holds a secret at all.

Strategy 2 lets the target service generate and store the secret, so Terraform only holds a reference. A managed database with `manage_master_user_password = true` is one example, because AWS RDS creates the password in Secrets Manager and rotates it there. Another is Cloud SQL IAM auth. Terraform stores only the secret's ARN or name, which is an address rather than the secret itself.

Strategy 3 creates the secret container but not the value. Terraform creates `aws_secretsmanager_secret` or `google_secret_manager_secret`. A CI step, an operator or a rotation Lambda sets the value out of band, so the value never enters state. The container is like a locked box that Terraform installs on the wall, while a person puts the key inside later.

Strategy 4 uses the ephemeral and write-only features of newer Terraform and OpenTofu versions. Ephemeral resources and values exist only during the run, and they are not persisted to state or plan. One example is reading a secret from a secret manager to use in a provider configuration or a write-only argument. Write-only arguments, named like `password_wo`, accept a value that is sent to the provider but never stored. Support depends on version and on each provider and resource, so verify it before you rely on it.

Strategy 5 reads the value at apply time from a secret manager, using a data source, and passes it into the resource. This is better than a hard-coded value, because the secret lives in one place and rotates in one place. But the value is still stored in state if the resource attribute persists it. Pair this approach with encrypted, access-controlled state.

Strategy 6 encrypts state. Use backend encryption and, in OpenTofu, client-side state and plan encryption. Client-side encryption means the state is scrambled before it leaves the machine, so the storage service only ever sees ciphertext. Restrict who can read the state, and keep separate state for each sensitivity level.

Strategy 7 is the last resort. Pass the value through environment variables, such as `TF_VAR_db_password`, taken from the CI secret store. Mark the variable `sensitive`, and accept that the value ends up in state. Use this only when nothing above it fits, and write down why.

The anti-patterns are worth memorising, because they are the mistakes that show up most often in real reviews. Committing `terraform.tfvars` with secrets is one, and generating long-lived access keys in Terraform and then outputting them is another. Others include storing secrets as plaintext `locals`, passing secrets through `-var` on a shared host, using `terraform_remote_state` outputs to move secrets between teams, and trusting `sensitive` as protection.

#### Examples

The first block below shows a variable that stays in state, followed by a managed alternative. The second block shows the ephemeral pattern. Read them one after the other. In the first block, the password is handed to Terraform, so Terraform keeps it. In the managed version, AWS creates the password and Terraform keeps only the address of the secret.

```hcl
variable "db_password" {
  type      = string
  sensitive = true                     # redacted in output; still in state
}

# Better: let AWS manage and rotate the master password
resource "aws_db_instance" "meta" {
  identifier                  = "mlflow-meta"
  engine                      = "postgres"
  instance_class              = "db.m6g.large"
  allocated_storage           = 100
  username                    = "mlflow"
  manage_master_user_password = true   # secret lives in Secrets Manager, rotated by AWS
  storage_encrypted           = true
  deletion_protection         = true
  lifecycle { prevent_destroy = true }
}
output "db_secret_arn" {
  value = aws_db_instance.meta.master_user_secret[0].secret_arn   # reference, not the secret
}

# Secret container only; value set elsewhere
resource "google_secret_manager_secret" "hf_token" {
  secret_id = "huggingface-token"
  replication { auto {} }
}
# the version is added by a controlled process (not in Terraform state)

# Consumers read secrets at runtime via IAM, not via Terraform outputs
resource "google_secret_manager_secret_iam_member" "trainer" {
  secret_id = google_secret_manager_secret.hf_token.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.trainer.email}"
}
```

The output exposes only the secret's ARN, which is a reference, and never the secret itself. A reader of the state can see where the secret lives, but not what it says. That is the difference between a map to the vault and the gold itself.

The Hugging Face token block shows the same idea for an API key. Terraform creates the box and grants the trainer's service account permission to open it. Someone else fills the box, and the trainer reads the value at runtime. Notice that the trainer never gets the value from a Terraform output, which is the step most teams get wrong.

```hcl
# Ephemeral pattern (illustrative; check your version's syntax and provider support)
ephemeral "aws_secretsmanager_secret_version" "db" {
  secret_id = aws_db_instance.meta.master_user_secret[0].secret_arn
}
provider "postgresql" {
  host     = aws_db_instance.meta.address
  username = "mlflow"
  password = jsondecode(ephemeral.aws_secretsmanager_secret_version.db.secret_string)["password"]   # not persisted in state
}
```

The comment on the last line notes that this password is not persisted in state. The value exists in memory while the run uses it, then it is gone. That is why the pattern needs a provider version that supports ephemeral values. An older version would quietly write the password into state, and nothing in the code would warn you.

#### Generated credentials

Sometimes Terraform itself must generate a secret, because nothing else can. Examples include a `random_password` for a service account or a `tls_private_key` for an internal endpoint. In that case, treat the state as a secret store, because it is one. Use an encrypted backend with KMS, versioning, tight IAM and audit logs. KMS is the cloud's key service, and a backend encrypted with KMS means the bucket holds only ciphertext without the key. Allow no human read access in production, so that only the pipeline identity can read the state.

Rotation is the next step. Rotate the secret periodically with `-replace=random_password.x`, which tells Terraform to throw away the old value and generate a new one on the next apply. Have consumers read it from a secret manager, so that the new value reaches them through the manager and not through a Terraform output. Never expose generated secrets as outputs. For TLS private keys, prefer issuing certificates from a CA, such as ACME, Vault PKI or cert-manager, so the keys never pass through Terraform. A CA, short for certificate authority, is the service that signs certificates, and the private key can be created on the machine that needs it.

For each secret, start at the top of this list and stop at the first strategy that your provider and version support. Walking the list in order keeps you from reaching for the convenient option too early.

### 3. Authenticating providers

A CI job runs `terraform plan` on every pull request, and it needs cloud access to do that. The question you have to answer is where that access comes from. Picture two options. In the first, the CI system holds a permanent key that opens every account, and a leaked log exposes that key for years. In the second, the CI job asks the cloud for a token that is short-lived and valid only for one role, and the token expires before anyone can misuse it. The second option is what this section is about.

Five principles guide the answer. Keep credentials out of code. Make them short-lived wherever you can. Grant least privilege per stack, so that a network stack cannot delete a database. Use separate identities for plan, which is read-only, and for apply, which can change things. And use separate identities for each environment, so that a mistake in dev cannot touch production.

Use this table to find the preferred mechanism for each platform. Most rows rely on federation or short-lived tokens. Federation means the CI system proves who it is with a signed token from its own identity provider, and the cloud trusts that proof. If you work with a GPU cloud, note that its row also allows service-account credentials, so check that provider's docs for auth modes.

| Platform | Preferred mechanism in CI | Notes |
|---|---|---|
| AWS | OIDC federation to an IAM role (`AssumeRoleWithWebIdentity`); `assume_role` in provider; instance/Task roles | Trust policy conditions on repo/branch/environment |
| GCP | Workload Identity Federation; service account impersonation (`impersonate_service_account`); ADC | No JSON keys |
| Azure | Federated credentials / managed identity (`use_oidc`, `use_msi`) | |
| Kubernetes/Helm | Short-lived tokens from cloud CLI exec plugin (`exec { command = "gke-gcloud-auth-plugin" }`), service account tokens | Avoid static kubeconfig with admin certs |
| Vault | JWT/OIDC auth from CI, AppRole for machines | Tokens with short TTL |
| GitHub/GitLab | App installation tokens, fine-grained PATs from a secret manager | |
| Nebius / CoreWeave / other GPU clouds | Service-account credentials or federated tokens supported by the provider; secrets from environment | Check provider docs for auth modes |

The two blocks below show how the AWS and GCP providers take their identity. Neither block contains a key. Instead, each one names a role or a service account, and the provider exchanges the CI system's own identity for a temporary credential. Read the AWS block first. It says, in effect, "become this role in the target account." The GCP block says, "act as this service account." In both cases the caller stays the same, and the permission comes from the role.

```hcl
provider "aws" {
  region = var.region
  assume_role {
    role_arn     = var.deploy_role_arn           # role in the target account
    session_name = "terraform-${var.env}"
  }
}

provider "google" {
  project                     = var.project_id
  region                      = var.region
  impersonate_service_account = var.tf_service_account    # CI identity impersonates a scoped SA
}
```

Provider configuration can use variables and data sources, but it cannot reliably depend on values that are unknown at plan time (see section 5). If ephemeral options exist for a secret, do not interpolate that secret into a provider block from a plain variable. Redact logs. And never store provider credentials in the same state they secure, because a state read would then reveal the key that unlocks the state.

Choose the federated mechanism for each platform first, and only then write its provider block. The provider block is the easy part, and the trust policy on the cloud side is where the real control lives.

### 4. Multiple provider configurations

Suppose your GPU capacity sits in two regions, and you want a checkpoint bucket in each. Checkpoints are the saved snapshots of a model during training, and losing them means losing hours of compute. Terraform needs a way to point one resource at one region and another resource at the other. Provider aliases do that. An alias is a second name for a provider configuration, so that a resource can choose which one to use.

#### Aliases

Start with the default provider configuration. Any resource that names no other provider uses it. An alias adds a second configuration, such as a second region or account. Each resource or data source selects its alias with the `provider` meta-argument. A meta-argument is a setting that Terraform itself understands, rather than the cloud API, and `provider` is one of them. If you omit that argument, Terraform uses the default, unaliased configuration.

The example below builds a small world with three configurations. The default lives in `us-east-1`. The `usw2` alias lives in `us-west-2`. The `shared_services` alias assumes a role in a separate account. Two buckets follow, and the second one names its alias explicitly.

```hcl
terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.60" }
  }
}

provider "aws" {            # default configuration
  region = "us-east-1"
}
provider "aws" {
  alias  = "usw2"
  region = "us-west-2"
}
provider "aws" {
  alias = "shared_services"
  region = "us-east-1"
  assume_role { role_arn = "arn:aws:iam::111111111111:role/terraform-shared" }
}

resource "aws_s3_bucket" "ckpt_east" { bucket = "acme-ckpt-use1" }
resource "aws_s3_bucket" "ckpt_west" {
  provider = aws.usw2
  bucket   = "acme-ckpt-usw2"
}
```

Aliases are static. They cannot be computed dynamically, and they cannot vary by a `for_each` key. This surprises people who expect to loop over regions. You cannot write a list of regions and let Terraform create one provider per entry. For N regions, you have three options. You can write N provider blocks and N module calls, which is verbose but clear. You can generate the files with a tool, such as Terragrunt, CDKTF or templating. Or you can use separate stacks per region, where each stack is a separate state with one region in it.

#### Passing providers to modules

Child modules inherit the default provider on their own. Any other configuration must be passed in explicitly, as the block below shows. The block calls the same module twice, once with the default provider and once with the west alias. The module code does not change between the two calls. Only the provider it receives changes, so one piece of code can build capacity in either region.

```hcl
module "pool_us" {
  source    = "../../modules/gpu-capacity"
  providers = { aws = aws }
}
module "pool_west" {
  source    = "../../modules/gpu-capacity"
  providers = { aws = aws.usw2 }
}
```

Inside the module, `configuration_aliases` declares the extra configuration that the module expects. This is how a module says, "I need a second provider, and the caller must hand it to me under this name." The declaration is a contract, and Terraform checks that the caller honours it.

```hcl
# inside the module
terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.peer]          # module expects an extra configuration
    }
  }
}
resource "aws_vpc_peering_connection_accepter" "this" {
  provider = aws.peer
  # ...
}
```

A module that declares its own `provider` block is hard to remove cleanly. The provider configuration disappears with the module, while its resources still need it. Such a module also cannot be used with `count` or `for_each`. For that reason, keep provider blocks in the root. The root is the top-level directory you run Terraform in, and it is the one place that should decide which regions and accounts exist.

### 8. Common mistakes

When you review code, watch for these mistakes. Each one reverses a point you read earlier in this chapter. A good review habit is to ask of each one, "where in this pull request would I see it?"

Believing `sensitive = true` protects state, plans or remote-state consumers is the first mistake. It is the most common one, and it is comforting, which is why it survives. Generating IAM access keys or private keys in Terraform and outputting them is another. One state that holds secrets for many teams, with broad `terraform_remote_state` access, is a third.

Static cloud keys in CI variables or `.tfvars` are a mistake, and so are admin credentials for every pipeline. Provider blocks inside child modules are another, along with attempts to `for_each` over providers. Sharing a default provider configuration across prod and dev accounts through the same credentials also belongs on the list, because one bad apply then reaches both.

Configuring the Kubernetes or Helm provider from a cluster created in the same apply is a mistake. Unpinned providers, a missing lock file in Git, and no mirror in restricted environments form the next group. Each of these lets a run differ from the last one without anyone choosing it.

Leaving `TF_LOG=DEBUG` on in CI is risky, because the debug output can carry tokens into the logs. So is having no rotation plan for credentials that Terraform created. A secret that never rotates is a secret that someone will eventually copy.

Start by checking whether any of your pipelines still treats `sensitive` as protection.

### 9. Interview angles

The questions below are angles an interviewer might take. Use them to test whether the chapter's ideas have stuck. Try to answer each one in two or three sentences, and then check your answer against the section that covers it.

- How do you handle secrets in Terraform? What does `sensitive` really do?
- How do you authenticate Terraform in CI to AWS/GCP without keys? (OIDC/WIF, scoped roles.)
- How do you deploy to multiple regions or accounts? What are provider aliases and their limits?
- Why shouldn't modules define providers? How do you pass them?
- How do you configure the Kubernetes provider for a cluster you also create? (layered stacks/data sources.)
- How do you protect the state file? Who may read it?
- How do you pin and verify providers? What does the lock file contain?
- What would you do if you discover a secret in state? (rotate, restrict, redesign, encrypt.)

Pick the two questions you find hardest, and answer them in your own words.

### Checkpoint questions (20)

<details>
<summary>1. List all seven places where a secret can leak in a Terraform workflow.</summary>

1. **`terraform.tfstate` (and `.tfstate.backup`):** It stores all resource and data-source attribute values in plaintext JSON.
2. **Saved plan files (`-out=tfplan`) and `plan.json` CI artifacts:** They hold every planned attribute value in plaintext.
3. **CLI variables (`-var="db_password=..."`):** They show up in shell history (`~/.bash_history`) and in `/proc/<pid>/cmdline` (`ps aux`).
4. **Committed `.tfvars` or `.tf` files in Git history.**
5. **`terraform output -json` and `terraform_remote_state` consumers:** Any consumer with state read access can read sensitive outputs.
6. **Provisioner (`local-exec` / `remote-exec`) stdout logs.**
7. **Debug logs (`TF_LOG=DEBUG` / `TF_LOG=TRACE`):** They dump raw HTTP and gRPC request payloads into CI logs.
</details>

<details>
<summary>2. In *Terraform: Up and Running* chapter 6, what are the three categories of secrets and the two secret storage architectures?</summary>

Table 6-1 lists three categories of secrets.

1. **Personal secrets:** Individual human credentials, stored in 1Password, pass, or the OS Keychain via **aws-vault**.
2. **Customer secrets:** End-user application credentials, hashed or managed in Auth0, Cognito or Okta.
3. **Infrastructure secrets:** Database passwords, API tokens and certificates used by services and automation.

The two storage architectures are these.

1. **File-based secret stores (AWS KMS with `aws_kms_secrets`, GCP KMS, PGP, sops):** They encrypt files in Git using KMS or age keys, and decrypt them in memory during runs.
2. **Centralized secret stores (HashiCorp Vault, AWS Secrets Manager, Google Secret Manager, Azure Key Vault):** They are dedicated API services with IAM, audit logs and rotation.
</details>

<details>
<summary>3. Why does reading a password from `data "aws_secretsmanager_secret_version"` (or `data "aws_kms_secrets"`) and passing it to `aws_db_instance.password` STILL leak the password into `terraform.tfstate` (*Terraform: Up and Running* chapter 6)?</summary>

Terraform records the password twice. It stores the values of the data source, `data.aws_secretsmanager_secret_version.creds.secret_string`, and it stores the `password` attribute of the target `aws_db_instance` resource. Keeping the secret out of `.tf` files in Git does not help, because `terraform.tfstate` still holds two plaintext copies of the password.
</details>

<details>
<summary>4. What are the four best ways to keep a database password or API token completely OUT of `terraform.tfstate`?</summary>

1. **Eliminate the password:** Use IAM database authentication for RDS or Cloud SQL, or Workload Identity on GCP or AWS, so no static password exists.
2. **Service-managed secrets (`manage_master_user_password = true`):** Tell AWS RDS to generate, store and rotate the master password directly in AWS Secrets Manager. Terraform stores only `master_user_secret[0].secret_arn` in state.
3. **Create the secret container only (`google_secret_manager_secret` or `aws_secretsmanager_secret`):** Terraform creates the empty secret metadata and IAM bindings (`roles/secretmanager.secretAccessor`). A separate CLI or rotation job fills in the secret version payload.
4. **Use `ephemeral` resources and write-only arguments (`password_wo`):** This works in Terraform 1.10+ or 1.11+, or in OpenTofu. You can also enable **OpenTofu client-side state encryption**.
</details>

<details>
<summary>5. How do `ephemeral` resources/variables and write-only arguments (`password_wo`) work in modern Terraform and OpenTofu?</summary>

- **`ephemeral "<type>" "<name>"` and `variable "..." { ephemeral = true }`:** These blocks exist only in memory during the current `plan` or `apply`. They are never written to `terraform.tfstate` or `tfplan` files. They suit a temporary token or password that a `provider` block or a write-only argument needs.
- **Write-only arguments (`password_wo` and `password_wo_version`):** A write-only argument accepts an ephemeral or sensitive value and sends it to the cloud API during create or update. It stores `null` in `terraform.tfstate`. Incrementing the integer `password_wo_version` is what triggers a future update.
</details>

<details>
<summary>6. How does `aws-vault` protect human engineers running Terraform locally (*Terraform: Up and Running* chapter 6)?</summary>

Plaintext `aws_access_key_id` and `aws_secret_access_key` values in `~/.aws/credentials` can be stolen by malware, an npm package or an accidental backup. `aws-vault add dev` avoids that by encrypting the credentials in your OS keychain. The keychain can be macOS Keychain, Windows Credential Manager, or Linux Secret Service or KWallet. Running `aws-vault exec dev -- terraform plan` calls AWS STS `GetSessionToken` or `AssumeRole`. It injects short-lived temporary `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` environment variables into that single child process only.
</details>

<details>
<summary>7. In *Terraform: Up and Running* chapter 6, how do you configure AWS IAM OIDC Federation for GitHub Actions in Terraform (`aws_iam_openid_connect_provider`)?</summary>

1. Create `resource "aws_iam_openid_connect_provider" "github_actions"` with `url = "https://token.actions.githubusercontent.com"`, `client_id_list = ["sts.amazonaws.com"]`, and `thumbprint_list = [data.tls_certificate.github.certificates[0].sha1_fingerprint]`.
2. Create an `aws_iam_role` whose `assume_role_policy` allows `sts:AssumeRoleWithWebIdentity` from that OIDC provider ARN, but only when `StringEquals` matches `"token.actions.githubusercontent.com:sub" = "repo:<ORG>/<REPO>:ref:refs/heads/main"`. That condition applies to the apply role.
3. In `.github/workflows/terraform.yml`, set `permissions: { id-token: write, contents: read }`, and use `aws-actions/configure-aws-credentials` with `role-to-assume: <ROLE_ARN>`.
</details>

<details>
<summary>8. How do EC2 instances or GKE pods running Terraform (such as self-hosted Atlantis or CI runners) authenticate to the cloud without static keys (*Terraform: Up and Running* chapter 6)?</summary>

- **On AWS EC2 or EKS:** Attach an **`aws_iam_instance_profile`** (built on an `aws_iam_role`) to the EC2 instance, or use IRSA or Pod Identity on EKS. The AWS provider queries the local Instance Metadata Service at `http://169.254.169.254/latest/meta-data/iam/security-credentials/...`, using IMDSv2 session tokens, for short-lived, auto-rotated credentials.
- **On GCP GCE or GKE:** Attach a scoped Google Service Account and Workload Identity. The `google` provider uses Application Default Credentials automatically, and it can impersonate per-environment roles through **`impersonate_service_account`**.
</details>

<details>
<summary>9. How do Provider Aliases (`alias = "usw2"`) work, and how do you select an aliased provider on a resource, data source or module (*Terraform: Up and Running* chapter 7)?</summary>

Define a default `provider "aws" { region = "us-east-1" }`, plus one or more aliased blocks such as `provider "aws" { alias = "usw2"; region = "us-west-2" }`. For example, a resource that sets `provider = aws.usw2` uses the us-west-2 region.

- **On a `resource` or `data` block:** Set **`provider = aws.usw2`**.
- **On a `module` block:** Pass the **`providers` map**, such as `providers = { aws = aws.usw2 }`. If the child module declares `configuration_aliases = [aws.primary, aws.replica]`, pass `providers = { aws.primary = aws, aws.replica = aws.usw2 }` instead.
</details>

<details>
<summary>10. Why can't you dynamically loop over provider blocks or pass `provider = aws.${each.key}` inside a `for_each` resource (*Terraform: Up and Running* chapter 7)?</summary>

In Terraform OSS, provider configurations and `provider = ...` references are static graph constructs. Terraform resolves them before `for_each` expands. Each `provider` block also spawns its own OS plugin subprocess over RPC, as chapter 7 explains. So you cannot write `provider = aws.${each.key}` in Terraform OSS. OpenTofu 1.9+ added support for `for_each` on `provider` blocks. In Terraform OSS, create one module block per region, or use separate per-region state stacks.
</details>

<details>
<summary>11. In *Terraform: Up and Running* chapter 7, why did launching an EC2 instance across two regions with the same hardcoded `ami` ID fail, and how do you fix it?</summary>

Unlike GCP's global image families, every AMI ID is scoped to a single AWS region. The `us-east-2` ID `ami-0fb653ca2d3203ac1` fails with `InvalidAMIID.NotFound` when it is used with `provider = aws.region_2`, which is `us-west-1`. The fix is to query `data "aws_ami"` in each region, using `provider = aws.region_1` and `provider = aws.region_2`. Filter on the owner `099720109477` and an image name pattern.
</details>

<details>
<summary>12. How does *Terraform: Up and Running* chapter 7 deploy a cross-region RDS MySQL primary and read replica using a single reusable module?</summary>

1. In `us-east-2` (`aws.region_1`), call `module "mysql_primary"` with `backup_retention_period = 1`. That setting is mandatory on RDS, because it enables automated backups for replication. Export `output "arn"` from the module.
2. In `us-west-1` (`aws.region_2`), call the exact same module as `module "mysql_replica"`. Pass `providers = { aws = aws.region_2 }` and `replicate_source_db = module.mysql_primary.arn`. That tells RDS to create a cross-region read replica instead of a standalone primary.
</details>

<details>
<summary>13. How do you use Provider Aliases with `assume_role` for multi-account AWS operations (*Terraform: Up and Running* chapter 7)?</summary>

Give each target account its own aliased provider with `assume_role`, as this block shows.

```hcl
provider "aws" {
  alias  = "prod"
  region = "us-east-1"
  assume_role {
    role_arn     = "arn:aws:iam::222222222222:role/OrganizationAccountAccessRole"
    session_name = "terraform-prod"
  }
}
```

When a module must create resources in both a parent or network account and a child or workload account, declare `configuration_aliases = [aws.parent, aws.child]` in `versions.tf`. The root module then passes `providers = { aws.parent = aws.mgmt, aws.child = aws.prod }`. For example, this covers a VPC peering requester in account A and an `aws_vpc_peering_connection_accepter` in account B.
</details>

<details>
<summary>14. Why is it dangerous to create a GKE or EKS cluster (`google_container_cluster` or `aws_eks_cluster`) and configure the `kubernetes` or `helm` provider in the same root module?</summary>

Terraform initializes providers before it evaluates the resource graph. When the cluster does not exist yet, `google_container_cluster.main.endpoint` is unknown during `plan`. The `kubernetes` or `helm` provider then fails to initialize, or connects to `localhost`. If you later replace the cluster or run `terraform destroy`, the `kubernetes` provider fails once the API server disappears, before the Kubernetes resources are deleted. Always separate Layer 1 (Cluster Provisioning) from Layer 2 (Kubernetes/Helm Add-ons) in separate states.
</details>

<details>
<summary>15. When configuring the `kubernetes` and `helm` providers in Layer 2, why is an `exec` credential plugin safer than `token = data.google_client_config.default.access_token`?</summary>

Using `token = data.google_client_config.default.access_token`, or `data.aws_eks_cluster_auth`, works. However, the data source writes its attributes into `terraform.tfstate`, including the short-lived OAuth2 bearer `access_token`. An `exec {}` block avoids this. Set `command = "gke-gcloud-auth-plugin"` or `aws eks get-token`, and the provider fetches the token itself at runtime, inside its subprocess. No token is stored in `terraform.tfstate`.
</details>

<details>
<summary>16. Why does `terraform init` fail in CI when a developer on an Apple Silicon Mac (`darwin_arm64`) commits `.terraform.lock.hcl` and CI runs on Linux (`linux_amd64`), and how do you fix it?</summary>

By default, `terraform init` records the binary `h1:` hash in `.terraform.lock.hcl` only for the current OS and architecture, here `darwin_arm64`. It records Registry `zh:` zip hashes alongside it. If a provider comes from a filesystem mirror or a non-standard source without `zh:` hashes, a `linux_amd64` CI runner fails with `checksum list has no SHA-256 hash fordarwin_arm64 / linux_amd64`. Fix it by running the following command before you commit `.terraform.lock.hcl`:

**`terraform providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64`**
</details>

<details>
<summary>17. How do `provider_installation` mirrors in `~/.terraformrc` and `TF_PLUGIN_CACHE_DIR` work in air-gapped or high-scale CI environments?</summary>

- **`TF_PLUGIN_CACHE_DIR="/var/cache/terraform/plugin-cache"`:** It caches provider binaries, which are often 100–300 MiB each, on a shared runner volume. `terraform init` then links or copies from local disk in 1 second, instead of downloading hundreds of megabytes on every PR.
- **`provider_installation` in `~/.terraformrc`:** It redirects provider downloads to an internal **`filesystem_mirror`** or an HTTPS **`network_mirror`**, with `include = ["registry.terraform.io/hashicorp/*"]`. It also sets `direct { exclude = ["registry.terraform.io/*/*"] }`, so CI runners never reach the public internet. They can install only vetted provider namespaces.
</details>

<details>
<summary>18. If Terraform generated a secret via `random_password.db` and you need to rotate it, how do you trigger rotation safely?</summary>

Run `terraform plan -replace="random_password.db" -out=tfplan`, or change a `keepers = { rotation_date = "2026-10" }` map on `random_password.db`. Keep in mind that rotating a single password in place causes brief authentication failures in running apps, until they reload the new secret. For zero downtime, use a secret manager with two-phase rotation (chapter 4.12), or use `manage_master_user_password = true` with AWS Secrets Manager rotation Lambdas.
</details>

<details>
<summary>19. What are your options when no Terraform provider exists for an internal AI platform service or hardware appliance?</summary>

Use these options, in order of durability.

1. **Write a custom Terraform provider in Go** with the **Terraform Plugin Framework** (`terraform-plugin-framework`), and publish it to your private registry or mirror.
2. **Delegate day-2 configuration to Ansible**, which CI or AWX/AAP invokes after Terraform outputs inventory.
3. For simple JSON CRUD endpoints, use a generic REST provider, `Mastercard/restapi`.
4. Use `data "external"` for read-only lookups. It runs a local script that reads JSON on `stdin` and emits a flat `map(string)` JSON on `stdout`. Use `terraform_data` with `local-exec` only as a last resort.
</details>

<details>
<summary>20. How do you write an OPA/Conftest policy that blocks PRs from creating static `aws_iam_access_key` or `google_service_account_key` resources in `plan.json`?</summary>

Look through `input.resource_changes[_]` in `plan.json`. The policy below denies any resource that creates one of the forbidden key types.

```rego
package terraform.security

FORBIDDEN_KEY_TYPES := {"aws_iam_access_key", "google_service_account_key"}

deny contains msg if {
  rc := input.resource_changes[_]
  rc.type in FORBIDDEN_KEY_TYPES
  "create" in rc.change.actions
  msg := sprintf("%s (%s) creates a static long-lived key; use OIDC / Workload Identity instead", [rc.address, rc.type])
}
```
</details>

## 4.23 Production-grade Terraform: structure, testing and team workflows

### 1. Repository structure

A new engineer's first question is usually where a change belongs. The repository layout answers that before anyone opens a file. Reusable building blocks live in one place, the stacks that actually deploy live in another, and each stack keeps its own state. Picture a city's street map. Each folder is a street with a clear address, so anyone can find a building without asking.

#### Live vs modules

The tree below shows one common layout. Read it as two halves. The top half, `modules/`, holds code that nothing deploys by itself. The `live/` half holds the deployable stacks, which are the things you actually run `apply` on.

```text
platform-infra/
├── modules/                         # reusable, versioned building blocks (or separate repo)
│   ├── network/  checkpoint-bucket/  gke-cluster/  gpu-pool/  iam-workload/
├── live/                            # deployable stacks (root modules); one state each
│   ├── _envcommon/                  # shared variable defaults (if using Terragrunt/Terramate)
│   ├── global/{iam,dns,tfstate}/
│   ├── prod/
│   │   ├── account.hcl              # account/project IDs, regions
│   │   ├── us-central1/
│   │   │   ├── network/ storage/ cluster/ gpu-pools/ observability/
│   │   └── europe-west4/ ...
│   ├── staging/ ...
│   └── lab/ ...
├── policies/                        # OPA/Rego, Checkov custom checks
├── tests/                           # integration tests (Terratest/pytest)
├── tools/                           # scripts, pre-commit config
├── .github/workflows/ or .gitlab-ci.yml
├── CODEOWNERS
└── docs/ (ADRs, runbooks)
```

The tree separates reusable code from deployable code. Each folder under `live/` is a root module with one state, so its path also tells a reviewer how far a change can reach. A change under `live/prod/us-central1/gpu-pools/` touches one pool in one region in production. A change under `modules/` can touch every stack that calls that module, which is why module changes need more review than stack changes.

Give every stack its own directory, and give every environment its own directory too. Do not use Git branches for environments (4.1). A stack's path expresses its blast radius, which makes that path the first thing to check in a review. Reviewers who see a path under `prod/` know to read the plan slowly.

Keep modules apart from live code. If you work inside a monorepo, a local path is fine during development. Higher environments should still consume modules through pinned versions, either Git tags or a registry, and the promotion process has to pin the version before production (4.20). A pinned version is a fixed label, so the code that production runs today is the code it ran yesterday.

Layer the stacks by dependency and by how often they change: global or foundation first, then network, storage, cluster, gpu-pools and add-ons (4.19, 4.25). Dependencies flow downward only, so a lower layer never reads from a higher one. The foundation changes rarely and is shared, while add-ons change often and belong to a single team. Putting the slow-changing layers at the bottom keeps the fast-changing ones from breaking the base.

Give each stack one owner, recorded in CODEOWNERS. CODEOWNERS is a file that maps paths to the people who must approve changes to them. The platform team owns shared foundations. A research team can own its own pools, with platform review of the module interface. The interface is the set of inputs and outputs that other people depend on, so it is the part that most needs a second pair of eyes.

Enforce naming and tagging standards through modules and policies. A tag is a label on a cloud resource, used for cost reports and ownership questions. The tags are `owner`, `cost_center`, `environment`, `managed_by=terraform`, and `ttl` for ephemeral stacks. The `ttl` tag marks a resource as temporary, so a cleanup job can find it later. When every resource carries these tags, a finance question such as "who runs this cluster?" has an answer in seconds.

Keep environment values in `terraform.tfvars`, or in a small `locals` or YAML data file per stack. Put no business logic in tfvars, and keep secrets out of it entirely (4.22). Business logic here means conditions and decisions, such as "if prod, use three zones." That kind of logic belongs in a module, where it can be tested, and tfvars should hold only plain values.

#### Orchestration of many stacks

Plain Terraform has no cross-stack orchestration, so you need a tool or a script for that job. Cross-stack orchestration means running several stacks in the right order, and skipping the ones that did not change. Plain Terraform handles one stack at a time, so once you have a dozen stacks, somebody has to keep track of the order. The table compares the common options.

| Tool | Idea | Notes |
|---|---|---|
| **Terragrunt** | Thin wrapper: DRY backend and provider config, `dependency` blocks, `run-all` ordering | Widely used; additional abstraction and its own learning curve |
| **Terramate** | Stack metadata, change detection (only stacks touched by a PR), code generation | Good with CI path filtering |
| **Terraform stacks / HCP** | First-party multi-stack orchestration with deployments | Platform-dependent; evolving |
| **Atlantis / Spacelift / env0 / Scalr / HCP workspaces** | PR-driven runs per project with locks, policies, dependencies | Choose by hosting and policy needs |
| **Make/scripts/CI matrix** | Simple per-directory loops | Fine for small estates; grows brittle |

Whichever tool you choose, you should plan only what changed (using path filters or change detection), apply in dependency order, serialise per state, and make it obvious to reviewers which stacks a PR affects. Serialise per state means only one run may change a given state at a time, so two applies cannot write over each other.

### 2. Production-readiness checklist

A stack that works on a laptop can still fail the first time it manages production. A laptop has one user, no reviewers, and no one else depending on the result. Production has all of those things. Before you let any stack or module near production, walk through the checklist below and tick every item. An unticked item is not a reason to panic. It is a question you must answer before the stack gets production rights.

**Correctness and safety**
- [ ] Pinned `required_version`, provider versions with lock file committed; module versions pinned.
- [ ] Remote state with locking, versioning, encryption; restricted access; tested restore (4.19).
- [ ] Stateful/irreplaceable resources have `prevent_destroy`, deletion protection, backups and are in a separate state.
- [ ] `plan` is clean (no unexpected changes) on a fresh checkout; `apply` twice is idempotent.
- [ ] Inputs validated (types, `validation`); sensible defaults; no hard-coded account IDs/regions.
- [ ] `moved` blocks accompany renames; no manual state surgery needed for upgrades.
- [ ] No `-target`, `local-exec` or `null_resource` hacks in the normal path; provisioners documented if present.

**Security and compliance**
- [ ] No secrets in code, tfvars, plans, logs; secrets designed per 4.22; state encryption.
- [ ] Least-privilege identities (OIDC), separate plan/apply, environment-specific roles.
- [ ] Encryption at rest and in transit by default; private networking; public exposure only deliberate.
- [ ] Logging/audit enabled (cloud audit logs, flow logs where policy requires), retention set.
- [ ] Security scanning (Checkov/Trivy/tfsec) and policy checks pass; exceptions tracked with owner and expiry.

**Operability**
- [ ] README with purpose, inputs/outputs, how to plan/apply, rollback, ownership, on-call contacts.
- [ ] Outputs documented and stable; consumers known.
- [ ] Monitoring/alerts defined for what the stack creates (quotas, node health, budget alerts).
- [ ] Drift detection scheduled; failure notifications routed.
- [ ] Cost labels and budgets; teardown procedure documented.
- [ ] Runbook for partial failure: what to do when an apply dies halfway (4.19).

**Quality**
- [ ] Formatted (`fmt`), validated, linted (`tflint`), docs generated (`terraform-docs`).
- [ ] Tests exist at appropriate levels (section 3); examples run in CI.
- [ ] Code review by owners; CHANGELOG for modules.

Why does production infrastructure take so long? Typical estimates give a sense of the scale: `1–2 weeks` for managed RDS, `2–4 weeks` for a stateless ASG, `2–4 months` for a stateful distributed datastore, and `6–36 months` for an end-to-end architecture. Teams get bogged down by accidental complexity and yak shaving (Seth Godin) when they underestimate the essential complexity (Fred Brooks, *The Mythical Man-Month*). Yak shaving is the chain of small, unrelated chores that appears when you set out to do one simple thing. Essential complexity is the work the problem itself demands, and it cannot be wished away. That essential complexity is the 20-item Production-Grade Infrastructure Checklist. It spans Install, Configure, Provision, Deploy, High Availability, Scalability, Performance, Networking, Security, Metrics, Logs, Backup & Restore, Cost Optimization, Documentation, and Tests.

Here is how to read those estimates. Suppose a team plans a service in two weeks, because the service itself is small. The estimate ignores the networking, the backups, the alerts and the runbook that production needs. The gap between the two weeks and the real schedule is the essential complexity, and it is better to see it on paper than during an outage.

Chapter 8 also makes three points worth carrying into your own code.

- Decompose large modules into small, composable functions. A composable module is one that you can combine with others like building blocks. The monolithic `webserver-cluster` module becomes `modules/cluster/asg-rolling-deploy`, `modules/networking/alb` and `modules/services/hello-world-app`. Each has matching `examples/` and `test/` folders, so callers can reuse the ASG or the ALB on their own. If you need only one of them, you can take just that module. The split matters because one team's needs rarely match another team's, and a single large module forces everyone to take the whole thing.
- Pin the Terraform CLI binary with `tfenv` and a `.terraform-version` file. Running `tfenv install 1.2.3 && tfenv use 1.2.3` alongside `required_version` keeps developer laptops and CI runners on the same CLI version. Without that pin, you cannot be sure which version ran your plan. Two engineers on two different CLI versions can produce two different plans from the same code.
- Treat escape hatches as a last resort. Reach for `provisioner "local-exec"` (with `when = destroy`), `provisioner "remote-exec"` or `data "external"` only when no native provider resource exists. Each one weakens the predictability of the plan, because Terraform cannot see inside what the script does. A `data "external"` program reads JSON arguments on `stdin` and writes a flat `map(string)` JSON object to `stdout`. A plan is only as trustworthy as the parts of it that Terraform can actually inspect.

Before a stack manages production, decide what you will do about every unchecked item on this list. A plain note such as "we accept this risk until the next quarter, owner Dana" is far better than a silent gap.

### 4. Team workflow

Suppose an engineer applies a change to shared production from a laptop. Nobody else reviewed the plan, and nobody can see what changed. The state now says one thing, the code says another, and the next person to run plan gets a confusing diff. Worse, nobody can tell later who made the change or why. The process below is built to stop that from happening.

#### Change lifecycle

The sequence diagram shows one change moving through every role. Follow the lines from left to right, and notice that the apply to production waits for a human approval. Each actor in the diagram has a single job, and the Git pull request is where they all meet.

Read the diagram from top to bottom. Code moves through a pull request first, then through staging, and only then reaches production behind an approval gate. Soak means waiting in staging for a while, so that a problem shows up before production sees it. When you review a change, you will see most of the rules below in action.

1. Plan on the PR, then apply on merge or through an approved command. Applying from laptops is forbidden for shared environments. The only exception is a logged break-glass path. A break-glass path is a deliberate, recorded way to skip the normal process during an emergency.
2. A saved plan that someone reviewed is the plan that gets applied (4.2). Stale plans fail and must be regenerated. A stale plan is one made against state that has since changed, so applying it could do something nobody reviewed.
3. Allow one apply per state at a time. Other PRs queue or lock, using Atlantis locks or CI concurrency groups. A lock is a marker that says "someone is changing this now, wait your turn."
4. Promote the same module versions and the same code from dev to staging to prod. Environment differences live only in variables. Do not merge the same change by hand into each environment, because the copies will drift apart.
5. Reviewers read the plan, not just the diff. They look for destroys, replacements (`-/+`), scope creep (resources unrelated to the PR) and cost changes. A replacement is a destroy followed by a create, so it is the change most likely to cause an outage. A PR template can carry a checklist: expected changes, rollback plan, blast radius, cost estimate, and customer or team impact.
6. Keep changes small and frequent. Separate refactors (state moves) from behaviour changes, and separate provider upgrades from feature work. When a single PR does three things, a reviewer cannot tell which one caused a problem.
7. Document a break-glass path for emergencies, such as a manual apply or a console change. Then require a follow-up PR that reconciles code and state within a day, plus a postmortem for any manual change. A postmortem is a short written review of what happened and what will change. Alert on out-of-band changes, meaning changes made outside the pipeline.
8. Run drift detection nightly (4.2). Owners triage the results. Chronic drift is a bug, either in the code or in the access controls. If the same drift shows up every night, someone is making changes that the code does not know about, and that is the thing to fix.
9. Use protected branches, signed commits (optional), required checks and CODEOWNERS (4.1). A protected branch cannot be changed by a direct push, so every change arrives through a reviewed pull request.
10. Give engineers read access to plans and state metadata, but not apply credentials. The pipeline holds apply rights. Production console access stays read-only, with break-glass elevation and audit logging. Elevation means a temporary, logged grant of more rights, and it expires on its own.

#### Atlantis-style flow (summary)

The Atlantis-style flow is driven by `atlantis.yaml`. That file lists projects (directories), workflows (init, plan, policy and apply steps), `apply_requirements: [approved, mergeable]`, and autoplan file patterns. Autoplan means Atlantis runs a plan on its own whenever a matching file changes in a pull request. Comments such as `atlantis plan -d live/prod/us-central1/gpu-pools` and `atlantis apply -d ...` start the runs. A reviewer types these as comments in the pull request, so the whole history stays in one place. Locks hold a project until the PR merges, and Conftest policy checks run after the plan. Equivalent flows exist in GitHub Actions or GitLab, using change detection through Terramate or path filters, and in HCP Terraform, using VCS-driven runs. A VCS-driven run is one that starts when a commit lands in the version control system.

#### Promotion with versions

Each environment pins its own module version. A pin is the exact version number in the `ref` argument. Staging points at the newest version, and production keeps the previous one until the change is promoted. This lets you watch the new version run in staging before production depends on it.

```hcl
# live/staging/.../gpu-pools/main.tf
module "pool" {
  source  = "git::https://git.example.com/platform/tf-modules.git//gpu-pool?ref=v2.4.0"   # newest in staging
  ...
}
# live/prod/.../gpu-pools/main.tf
module "pool" {
  source  = "git::https://git.example.com/platform/tf-modules.git//gpu-pool?ref=v2.3.1"   # previous until promoted
  ...
}
```

To promote, you open a PR that bumps `ref` in production once staging has soaked. Renovate can open those PRs for each environment automatically. Renovate is a bot that watches for new versions and opens the pull request for you, so the promotion itself is reviewed like any other change.

### 9. Common mistakes

Most Terraform problems on GPU estates repeat a few mistakes. Check your team against this list, and be honest about which ones you recognise.

- Running one repository or one state for the whole company, or working without module versioning discipline. One giant state means one mistake can reach everything.
- Applying from laptops with shared admin credentials, which leaves no audit trail. An audit trail is the record of who changed what, and shared credentials erase it.
- Reviewing PRs as code without reading the plan, and skipping policy checks for cost and security.
- Creating a branch per environment, then re-applying the same change by hand to each one.
- Testing only in production, or writing integration tests that leak resources and money.
- Leaving versions unpinned, and planning an "upgrade day" every two years.
- Mixing refactors with feature changes, or doing manual state surgery without a runbook. Manual state surgery means editing the state file by hand, which is risky and easy to get wrong.
- Running without drift detection, and tolerating console changes over time.
- Treating GPU capacity like elastic CPU, by recreating nodes without capacity reservations or drains.
- Leaving ownership unclear, so that stacks exist that nobody maintains.

Pick the mistake your team makes most often, and fix that one first. A single fix to the most common habit usually does more than a long list of small ones.

### 10. Interview angles

Use these questions to check whether you can explain the design to someone else. Practise answering each one out loud, as if a hiring manager were listening, and keep your answer under a minute.

- "How would you structure Terraform for dev/stage/prod across multiple regions and teams?"
- "Describe your Terraform CI/CD workflow. What blocks a bad change?"
- "How do you test Terraform code?"
- "What guardrails would you put on GPU spend and exposure?"
- "How do you handle emergency console changes?"
- "How do you upgrade providers or Terraform across 100 stacks?"
- "Terragrunt vs Atlantis vs HCP Terraform vs Terramate?"
- "How do you avoid disrupting running training jobs during infrastructure changes?"

### Checkpoint questions (20)

<details>
<summary>1. What is the \"Golden Rule of Terraform\" (Terraform: Up and Running, chapter 10), and why does using separate `stage` and `prod` Git branches violate it?</summary>

**The Golden Rule of Terraform:** *\"The `main` branch of the `live` repository should be a 1:1 representation of what is actually deployed in production.\"*
Long-lived `stage` and `prod` branches drift apart. Suppose Anna tests an instance-type change on `stage` while Bill merges a tag change to `prod`. Every promotion then becomes an error-prone `git merge`, which can overwrite production settings or apply unreviewed staging experiments.
</details>

<details>
<summary>2. In Terraform: Up and Running, chapter 8, what are the three reasons building production-grade infrastructure takes so long, and what is the cure?</summary>

First, DevOps is young. Its tooling and conventions are still maturing, in what has been called its "Stone Age", while application frameworks have had decades. Second, you can fall into yak shaving (Seth Godin). Deploying one service drags you into VPCs, IAM roles, KMS keys, TLS certificates and CI runners. That is accidental complexity. Third, production infrastructure needs about 20 distinct concerns, such as HA, scaling, networking, encryption, metrics, logs, backups, DR, cost and tests. That is essential complexity (Fred Brooks).
The cure is to build and consume small, composable, versioned, pre-tested modules. Teams then assemble proven building blocks instead of reinventing the 20-item checklist from scratch.
</details>

<details>
<summary>3. Why did Terraform: Up and Running, chapter 8 split the `webserver-cluster` module into `asg-rolling-deploy`, `alb`, and `hello-world-app`?</summary>

A single `webserver-cluster` module creates both an Auto Scaling Group and an Application Load Balancer. That forces every microservice to deploy its own separate $20+/month ALB. It also rules out background worker services that need an ASG without an ALB. Splitting the code into **`modules/cluster/asg-rolling-deploy`** and **`modules/networking/alb`**, and composing them inside **`modules/services/hello-world-app`**, solves both problems. Teams can use the high-level `hello-world-app`, or share one `alb` across 10 `asg-rolling-deploy` services.
</details>

<details>
<summary>4. How does `tfenv` (`.terraform-version`) complement `required_version` in `versions.tf` (Terraform: Up and Running, chapter 8)?</summary>

- **`required_version = ">= 1.6.0, < 2.0.0"` in `versions.tf`:** Tells Terraform to abort if someone runs an incompatible CLI version.
- **`.terraform-version` with `tfenv` (or `tofuenv`, `asdf` or `mise`):** Installs and switches the developer's or CI runner's CLI to the exact pinned version, such as `1.8.5`, when you enter the repository. The commands are `tfenv install` and `tfenv use`.
</details>

<details>
<summary>5. How does `data "external"` work as a Terraform escape hatch, and what are its rules (Terraform: Up and Running, chapter 8)?</summary>

`data "external" "<name>"` runs an external program during the **`plan` phase**. For example, `program = ["python3", "${path.module}/query.py"]` starts a script. Terraform writes the `query = { ... }` map as a JSON object to the script's **`stdin`**. The script must be strictly **read-only**, with no side effects, because it runs on every `plan`. It prints a flat **`map(string)` JSON object** (`{"key": "value"}`) to **`stdout`**, and Terraform exposes it at `data.external.<name>.result.<key>`.
</details>

<details>
<summary>6. How do Terragrunt's `remote_state`, `find_in_parent_folders()`, `path_relative_to_include()`, and `dependency` blocks keep `live/` DRY (Terraform: Up and Running, chapter 10)?</summary>

Three pieces do the work. First, the top-level `live/prod/terragrunt.hcl` defines `remote_state { backend = "s3"; generate = { path = "backend.tf", if_exists = "overwrite" }; config = { key = "${path_relative_to_include()}/terraform.tfstate" ... } }` once. Second, each child stack, such as `live/prod/us-central1/gpu-pools/terragrunt.hcl`, includes the parent with **`include { path = find_in_parent_folders() }`**. It inherits the S3 bucket and gets its own state key, `us-central1/gpu-pools/terraform.tfstate`, without writing a `backend.tf` file. Third, **`dependency "cluster" { config_path = "../cluster" }`** reads the outputs of `../cluster` through `dependency.cluster.outputs.name`. It also tells **`terragrunt run-all`** to apply `cluster` before `gpu-pools`.
</details>

<details>
<summary>7. In Terraform: Up and Running, chapter 9, how does dependency injection (`var.mysql_config`) make a Terraform module easier to unit-test?</summary>

If `modules/services/hello-world-app` reads database details straight from `data "terraform_remote_state" "db"`, you cannot test it without a real S3 bucket holding a real MySQL state file. Add an optional object variable, **`var.mysql_config` (`default = null`)**. Set `count = var.mysql_config == null ? 1 : 0` on the remote state data source, and use `local.mysql_config = var.mysql_config == null ? data.terraform_remote_state.db[0].outputs : var.mysql_config`. Unit tests can then pass a fake `{ address = "mock-db", port = 3306 }` object directly.
</details>

<details>
<summary>8. Why must every Terratest integration test use `random.UniqueId()` in resource names and `defer terraform.Destroy(t, opts)` (Terraform: Up and Running, chapter 9)?</summary>

- **`random.UniqueId()`:** When several CI jobs or `t.Parallel()` tests run at once in the same sandbox cloud account, fixed names such as `hello-world-alb`, S3 bucket names or IAM role names collide and fail. Appending a 6-character lowercase `random.UniqueId()` suffix gives each test run its own namespace.
- **`defer terraform.Destroy(t, opts)`:** Makes sure cleanup still runs if an assertion panics or fails midway. Go's `defer` stack still calls `terraform destroy`, so expensive resources come down. A nightly **`cloud-nuke` / `aws-nuke`** reaper job backs this up for crashed runners.
</details>

<details>
<summary>9. How does `test_structure.RunTestStage` with `SKIP_<stage>=true` speed up local Terratest development from 15 minutes to 15 seconds (Terraform: Up and Running, chapter 9)?</summary>

Split an integration test into named stages: `deploy_db`, `deploy_app`, `validate_app`, `teardown_app` and `teardown_db`. Wrap each one in `test_structure.RunTestStage(t, "deploy_db", func() { ... })`, and save `terraform.Options` to disk with `test_structure.SaveTerraformOptions`. Run `deploy_db` once. On later runs, pass **`SKIP_deploy_db=true SKIP_teardown_db=true SKIP_teardown_app=true go test`**. Only the application layer is then re-applied and validated, against the test database that is already running.
</details>

<details>
<summary>10. Why does Terraform: Up and Running, chapter 9 recommend testing full-stack integration in a persistent `staging` environment rather than spinning up the entire company stack from scratch on every commit?</summary>

Building a whole multi-layer production architecture from scratch on every commit takes 45–90 minutes. It is expensive, and it is flaky, because transient cloud API errors such as DNS propagation, certificate issuance and API throttling keep turning up. If you plan your test suite around that, split the work across three layers:
- Run fast **static, plan-level unit tests (`terraform test`) and policy checks** on every PR.
- Run **isolated per-module integration tests (`Terratest`)** in a sandbox when modules change.
- Validate **full-stack integration** by promoting versioned modules through a persistent, production-like **`staging`** environment.
</details>

<details>
<summary>11. What five things must a human reviewer check when reading a `terraform plan` comment on a pull request?</summary>

Never approve a Terraform PR by reading only the `.tf` code diff. Check the computed plan for five things. First, unexpected destroys (`-`) or replacements (`-/+` or `+/-`), especially on stateful resources such as databases, buckets, GKE clusters and reserved GPU pools. Second, the blast radius in the count summary, `Plan: X to add, Y to change, Z to destroy`. Does a 2-line `.tf` edit touch 40 resources? If it does, you need to know why before you approve. Third, `(known after apply)` values that spread, which can happen when a `depends_on` is too broad. Fourth, new security or network exposure, such as `0.0.0.0/0` rules, public buckets or wildcard IAM roles. Fifth, cost and quota impact through `Infracost`. Does the change match the approved GPU count and budget?
</details>

<details>
<summary>12. How do you promote a change from `staging` to `prod` without copy-pasting business logic or merging branches (Terraform: Up and Running, chapter 10)?</summary>

All resource logic lives in versioned modules in the `modules` repository, pinned with `?ref=v2.4.0`. The `live/staging/.../main.tf` and `live/prod/.../main.tf` files are thin 15-line wrappers that call that module. Promotion takes three steps. First, merge the module change and tag **`v2.4.0`**. Second, open a PR that bumps `live/staging/` from `?ref=v2.3.1` to **`?ref=v2.4.0`**, review the staging plan, merge, apply and soak. Third, open a PR that bumps `live/prod/` the same way, review the production plan, obtain the required approval and merge. If production regresses, a 1-line PR reverting `live/prod/` to `?ref=v2.3.1` rolls it back.
</details>

<details>
<summary>13. What AI-infrastructure-specific networking mistake can silently cut distributed training bandwidth in half if not caught by a CI policy check?</summary>

Some high-end GPU instance types need secondary RDMA or EFA interfaces, jumbo frames and compact placement. Examples include AWS `p5.48xlarge` and `p4d.24xlarge`, with 32 and 4 **EFA** NICs, and GCP `a3-highgpu-8g` and `a3-megagpu-8g`, with 4 and 8 **GPUDirect-TCPX / gVNIC** interfaces. Those instances also need jumbo frames (`mtu = 8896`) and **`COMPACT`** placement policies, attached explicitly in the launch template or instance config. If a Terraform configuration leaves out the secondary NIC blocks or the placement policy, the VMs still boot with 8 GPUs. NCCL then falls back to the single primary management NIC, which cuts multi-node training speed by 4x–8x. An OPA or Conftest policy on `plan.json` should assert that every `a3-highgpu-8g` or `p5.48xlarge` resource includes the required NIC and placement blocks.
</details>

<details>
<summary>14. Why is recreating GPU nodes (`-/+`) dangerous when capacity is backed by Cloud Reservations or Capacity Blocks?</summary>

Cloud GPU capacity, such as `H100` or `B200`, is scarce. It is often tied to a specific **zone**, a **reservation ID (`reservation_affinity`)** or an AWS Capacity Block. If a Terraform change forces a `-/+` replacement of a GPU node pool, the cloud API may fail to allocate new GPUs when `create_before_destroy` goes past your reserved quota. Or, if `destroy` runs first on on-demand or spot capacity, another customer may claim those GPUs before your `create` call runs. So protect reservation resources with `prevent_destroy = true`, and coordinate node updates through rolling `max_surge` and `max_unavailable` settings that stay within the reservation quota.
</details>

<details>
<summary>15. How should Terraform changes to active GPU node pools coordinate with Slurm or Kubernetes job schedulers?</summary>

Never let `terraform apply` abruptly terminate nodes that run multi-day training jobs. Enforce maintenance windows or capacity-drain gates in CI. Before you scale down or replace a node pool or instance group, cordon and drain the target nodes. In Kubernetes, use `kubectl drain` or `k8s_drain`, which respects `PodDisruptionBudget`s. In Slurm, set `scontrol update State=DRAIN` and wait for `squeue` to empty. Or hand rolling replacement to the cluster's managed node-pool upgrade controller, which cordons and drains each node automatically before it replaces the VM.
</details>

<details>
<summary>16. What is the correct procedure when an on-call engineer must make an emergency \"break-glass\" change in the cloud console during an outage?</summary>

Use audited, time-bounded break-glass elevation to mitigate the immediate incident. Then, within 24 hours and before you close the incident, open a reconciliation PR in the `live` repository. That PR either codifies the console change into `.tf` files, importing any new resource with an `import {}` block, or reverts the temporary workaround. It should end with a clean **`terraform plan` showing `No changes`**. Finally, add a policy, test or runbook improvement to the postmortem.
</details>

<details>
<summary>17. How should a team safely upgrade Terraform Core or a major Provider version (`hashicorp/google` `v5 -> v6`) across 50 live stacks?</summary>

Follow these steps. Never mix a provider or core upgrade with feature changes in the same PR. Read the provider's major-version upgrade guide. Update the version constraint and `.terraform.lock.hcl` with `terraform init -upgrade`, starting with one `lab` or `staging` stack. Run `terraform plan` and confirm **`0 to add, 0 to change, 0 to destroy`**, or only the expected benign schema migrations. Then roll the upgrade out stack by stack, or layer by layer, from `lab` to `staging` to `prod`.
</details>

<details>
<summary>18. What is `Infracost`, and how does it fit into a pull-request workflow for GPU infrastructure?</summary>

**`Infracost`** parses Terraform plans (`plan.json`) in CI. It queries cloud pricing APIs for each added, changed or removed resource, such as 16 `a3-highgpu-8g` instances or 500 TiB of provisioned IOPS storage. It posts a monthly cost diff table as a PR comment. It can also trigger an OPA or Conftest policy denial when a PR raises monthly spend above a set threshold, such as `+$10,000/month`, without a finance or director approval label.
</details>

<details>
<summary>19. Compare `Terragrunt`, `Terramate`, and `Atlantis` for managing multi-stack Terraform repositories.</summary>

- **Terragrunt:** A CLI wrapper around `terragrunt.hcl` files. It generates DRY `backend.tf` and `provider.tf` files, wires cross-stack `dependency` outputs, and runs multi-stack graphs with `terragrunt run-all`.
- **Terramate:** A lightweight code generator and Git change-detection orchestrator. `terramate run --changed -- terraform plan` runs commands only in the stacks that the current PR or commit range changes.
- **Atlantis:** A self-hosted pull-request automation server. It listens to GitHub or GitLab webhooks and locks the modified stack directories per PR. It runs `plan` and `conftest`, posts PR comments, and runs `apply` when someone comments `atlantis apply`. Teams often combine it with Terragrunt or Terramate.
</details>

<details>
<summary>20. In Terraform: Up and Running, chapter 10, what are the three practical rules for migrating an existing organization from manual operations to Terraform?</summary>

1. **Convince your boss by framing business value and opportunity cost.** Focus on concrete reductions in outage recovery time, deployment lead time and cloud cost visibility, rather than on enthusiasm for the tool.
2. **Work incrementally, and never attempt a "ground-up rewrite".** Keep existing workloads running, adopt new infrastructure in Terraform first, and import existing resources one high-value layer at a time using `import {}` blocks.
3. **Give the team time to learn.** Provide golden-path module templates, clear `README`s (*Readme-Driven Development*), pair reviews and a safe sandbox account with `cloud-nuke` budgets.
</details>
