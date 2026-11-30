---
id: ph-06-iac
title: "6. Infrastructure as code: Terraform and Ansible"
sidebar_label: "6. Terraform and Ansible"
sidebar_position: 6
description: "Infrastructure as code basics to advanced: Terraform state, plan, modules and safe changes, and Ansible inventory, playbooks, idempotence and roles."
---

# 6. Infrastructure as code: Terraform and Ansible

**Infrastructure as code** means you describe servers, networks and configuration in files, keep them in Git, review them, and apply them with a tool. The result is repeatable, reviewable and recoverable.

The two tools solve different halves of the problem:

| | Terraform | Ansible |
|---|---|---|
| Job | **Create** infrastructure (networks, VMs, clusters, DNS) | **Configure** machines (packages, files, services) |
| Style | Declarative: describe the end state | Mostly declarative tasks run in order |
| Remembers state | Yes, in a state file | No, it inspects the machine each run |
| Connects by | Cloud and provider APIs | SSH (agentless) |

A common flow: Terraform builds the machines, then Ansible configures them.

## 6.1 Terraform basics

You write `.tf` files in HCL. The key blocks:

```hcl
terraform {
  required_providers {
    google = { source = "hashicorp/google", version = "~> 5.0" }
  }
}

provider "google" {
  project = var.project
  region  = var.region
}

variable "project" { type = string }
variable "region"  { default = "europe-west4" }

resource "google_compute_instance" "web" {
  name         = "web-1"
  machine_type = "e2-medium"
  zone         = "${var.region}-a"
  # boot_disk, network_interface omitted
}

output "web_ip" {
  value = google_compute_instance.web.network_interface[0].network_ip
}
```

- **Provider**: the plugin that talks to a platform's API.
- **Resource**: one thing to create. Its address is `type.name`.
- **Variable**: an input. **Output**: a value you expose. **Local**: a named expression.
- **Data source**: reads something that already exists.
- A reference such as `google_compute_instance.web.id` also creates a **dependency**, so Terraform builds things in the right order.

## 6.2 The workflow

```bash
terraform init       # download providers and set up the backend
terraform fmt        # format
terraform validate   # check syntax
terraform plan       # show what would change
terraform apply      # make the change
terraform destroy    # remove everything it manages
```

Always read the plan. It marks each change: `+` create, `~` update in place, `-` destroy, and `-/+` replace (destroy then create). A replace of a database or a node pool is the line to stop on.

## 6.3 State

Terraform records what it created in a **state file**. It compares your code, the state and reality to compute the plan. The state maps each resource address to a real object ID.

- Never edit state by hand. Use `terraform state list`, `terraform state show`, `terraform state mv` and `terraform import`.
- State can contain secrets, so protect it.
- For a team, use a **remote backend** (a cloud storage bucket) with **locking**, so two people cannot apply at once and everyone shares one state.
- **Drift** is when reality changed outside Terraform. `plan` shows it, and `apply` pulls reality back to the code.

## 6.4 Making changes safely

- **Renaming a resource or a map key** changes its address. Terraform sees "old one removed, new one added" and plans a destroy and create. Use a `moved` block (or `terraform state mv`) to tell it the object is the same.
- `count` identifies resources by index and `for_each` by key. Prefer `for_each`, because removing one item from the middle of a `count` list shifts all later ones.
- `lifecycle { prevent_destroy = true }` protects critical resources. `create_before_destroy` avoids downtime on replacement. `ignore_changes` skips fields something else manages.
- Pin provider and module versions so a new release cannot change your plan unexpectedly.
- Keep secrets out of code. Use a secret manager or environment variables and mark variables `sensitive = true`.

## 6.5 Modules and structure

A **module** is a reusable folder of Terraform code with inputs and outputs. Call it like this:

```hcl
module "cluster" {
  source  = "./modules/k8s-cluster"
  name    = "prod"
  version_pin = "1.31"
}
```

Good modules expose a small set of validated inputs, hide details, and output what callers need. Separate **environments** (dev, staging, prod) with separate state, either through separate folders or workspaces, so a mistake in dev cannot touch prod. Split state by blast radius: network, cluster and applications each have their own state.

In CI, run `fmt`, `validate` and `plan` on every pull request, show the plan for review, and run `apply` only after approval, from the main branch.

## 6.6 Ansible basics

Ansible connects over SSH, runs small **modules** on the target, and needs nothing installed there except Python.

**Inventory** lists the machines and groups them:

```ini
[web]
web1.example.com
web2.example.com

[db]
db1.example.com

[all:vars]
ansible_user=ubuntu
```

**A playbook** maps hosts to tasks:

```yaml
- name: Configure web servers
  hosts: web
  become: true
  vars:
    app_port: 8080
  tasks:
    - name: Install nginx
      ansible.builtin.apt:
        name: nginx
        state: present
        update_cache: true

    - name: Deploy config
      ansible.builtin.template:
        src: nginx.conf.j2
        dest: /etc/nginx/nginx.conf
      notify: Reload nginx

    - name: Ensure nginx is running
      ansible.builtin.service:
        name: nginx
        state: started
        enabled: true

  handlers:
    - name: Reload nginx
      ansible.builtin.service:
        name: nginx
        state: reloaded
```

- **Idempotence**: a good task describes a desired state (`state: present`), so running the playbook twice changes nothing the second time. Avoid raw `shell` and `command` tasks where a module exists, because they are not idempotent by default.
- **Handlers** run only when a task reports a change, and only once at the end. That is how config changes trigger a single reload.
- **Variables** come from inventory, group and host variable files, the playbook, or the command line. **Templates** (Jinja2) fill files from variables.
- **Roles** package tasks, templates, handlers and defaults into a reusable unit.
- **Ansible Vault** encrypts secrets in files.

```bash
ansible all -m ping -i inventory.ini               # can I reach everything?
ansible-playbook -i inventory.ini site.yml --check --diff   # dry run
ansible-playbook -i inventory.ini site.yml --limit web1     # one host
ansible-playbook -i inventory.ini site.yml -t config        # tagged tasks
```

Use `--check --diff` before running for real, and use `serial: 1` or a small batch to roll changes across hosts gradually.

## 6.7 Choosing between them

- Creating or changing cloud resources, networks, clusters, DNS: **Terraform**.
- Installing packages, templating config files, managing services on machines: **Ansible**.
- Inside Kubernetes the same idea applies with YAML manifests, Helm or Kustomize, applied by a GitOps tool.
- Prefer **immutable** infrastructure where you can: build a new image or node and replace the old one, instead of changing a running machine by hand.

## 6.8 Closing questions: answer aloud

1. What problem does infrastructure as code solve?
2. Explain init, plan, apply and what a plan's `+`, `~`, `-` and `-/+` mean.
3. What is Terraform state, and why use a remote backend with locking?
4. You rename a resource and the plan shows destroy and create. Why, and how do you fix it?
5. What is drift, and how do you detect it?
6. `count` versus `for_each`: which and why?
7. How do you protect a production database from accidental destruction?
8. What does idempotent mean in Ansible, and which tasks break it?
9. What are handlers, and why do they exist?
10. When do you use Terraform, and when Ansible?
