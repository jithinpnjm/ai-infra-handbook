---
id: "tr-k8s-07"
title: "Bare-metal Kubernetes with kubeadm"
sidebar_label: "7. Bare-metal Kubernetes"
sidebar_position: 7
description: "What managed Kubernetes hides, and how to build, join, network, store, upgrade and troubleshoot a bare-metal cluster with kubeadm, including HA control planes, MetalLB, storage options, air-gapped installs and GPU worker nodes, with console cases."
---

# Bare-metal Kubernetes with kubeadm

Most engineers learn Kubernetes on a managed service. The provider builds the control plane, runs the database behind it, and gives you a load balancer when you ask for one. Those services make the first cluster easy. They also hide the parts that break on a bad day.

This chapter covers the other side. On bare metal, you own every layer. You pick the operating system, prepare each machine, start the control plane, choose the network plugin, provide the load balancer and the storage, and decide how the machines are replaced. The interview round will probe this, because a GPU cluster in a colocation site or on-premises almost never has a managed control plane behind it.

Each part starts with plain definitions, then the theory, then the depth that an interview round asks for. The lab steps in this chapter were not run on live hardware. Treat each output you see as something to check against your own machines.

## Why this matters for AI infrastructure

Suppose you inherit a GPU cluster and nobody left a runbook. Nobody can tell you which settings were chosen on purpose and which were left at their defaults. A node is misbehaving, and you have no picture of what healthy looks like. Before you can say what is wrong with one node, you need a clear picture of a good one.

Many GPU clusters leave you in exactly this spot. On-premises DGX and HGX systems, colocation sites and some GPU clouds do not give you a managed Kubernetes control plane. You install and run Kubernetes yourself, often with kubeadm, Kubespray, Base Command Manager or a vendor distribution. DGX and HGX are NVIDIA's standard GPU server designs.

Even if you later move to a managed service, building a cluster by hand once teaches you what each component does. You learn what must be true of a node before Kubernetes can run on it. Those things are the kernel modules, the sysctls, swap, the container runtime and cgroups. You also learn how certificates and kubeconfig files fit together. You will meet the same pieces again on the day a worker refuses to join, or the day the network plugin will not start.

## Prerequisites and outcomes

This chapter builds on the Linux chapters, which cover processes, the kernel and the network stack. It also builds on the Kubernetes chapters on the API, pods, networking and storage. Those skills let you read the output of each step, instead of copying commands you do not understand. The list below works as a self-check. If a line feels unfamiliar when you reach it, go back and read that step again slowly, ideally on a virtual machine you can break and rebuild.

- Prepare each node with its OS settings, kernel modules, sysctls, swap, time, hostname, firewall and container runtime, and explain why each step is needed.
- Install `kubeadm`, `kubelet` and `kubectl` at matching versions and run `kubeadm init` with a config file. Explain every phase and artefact it produces: certificates, kubeconfigs, static pod manifests, bootstrap tokens, and the CoreDNS and kube-proxy add-ons.
- Install a network plugin (CNI), join workers, label and taint nodes, deploy a test application and Service, and verify cluster health.
- Build a highly available control plane with three API servers behind a virtual IP or load balancer, using stacked etcd, and add or remove control-plane nodes.
- Give Services of type LoadBalancer an address on bare metal, and explain the two MetalLB modes.
- Choose a storage option for bare metal and explain its trade-offs.
- Add a GPU node and verify GPU scheduling, which previews the GPU part of this round.
- Troubleshoot the common failure modes of kubeadm clusters.

## Basics before you start

In simple words, bare metal means a physical server with no hypervisor under it. You install the operating system straight onto the hardware, and you run the cluster on those machines. The word "bare" means nothing sits between the machine and your software.

A few terms come up in every part of this chapter.

- Control plane. The set of components that decide what runs where. It includes the API server, the scheduler, the controller manager and etcd.
- Node. A machine that runs pods. A worker is a node that runs your workloads. A control-plane node runs the control plane.
- kubelet. The agent on each node. It starts the containers that the control plane asks for, and it reports back.
- kubeadm. The command-line tool that builds the control plane and joins nodes. It writes the files and starts the components.
- CNI. The Container Network Interface. It is the standard way a network plugin gives each pod an address.
- etcd. The database that stores every object in the cluster. Only the API server talks to it.
- Virtual IP (VIP). One address that moves between machines. Clients use it, and the machine that holds it answers.

A tiny example shows the difference. On a managed service, you click "create cluster" and the provider runs the API server and etcd for you. On bare metal, you run `kubeadm init` on a machine you own, and that machine now runs the API server and etcd. If etcd breaks, nobody else will restore it for you.

## 1. What a managed service hides, and what bare metal gives back

### Basics before you start

In simple words, a managed service is a Kubernetes cluster that a cloud provider runs for you. You still deploy your apps, but the provider runs the control plane machines, the database, the upgrades and often the load balancer. You pay a fee, and you accept the limits the provider sets.

Bare metal flips that deal. You get full control, and you also get every chore. Read the table below slowly. Each row is a job that a managed service does quietly and that you must do yourself on bare metal.

| Layer | Managed service | Bare metal with kubeadm |
|---|---|---|
| Control plane machines | Provider creates and replaces them | You provision them, set static IPs and keep them healthy |
| API server and etcd | Provider runs, backs up and upgrades them | You run them as static pods and back up etcd |
| Certificates | Provider rotates them | You renew them with kubeadm or automation |
| Load balancer for the API | Provider gives a load balancer | You provide a VIP with kube-vip, or HAProxy with keepalived |
| Load balancer for Services | Cloud load balancer on Service type LoadBalancer | You provide MetalLB or another tool |
| Node images | Provider publishes and patches them | You build or choose the OS image |
| Storage | Cloud block and file storage through CSI | You choose local disks, Ceph, NFS or another CSI driver |
| Networking | Provider integrates the CNI with the cloud network | You choose and install the CNI and route the traffic |
| Upgrades | Provider offers one-click or scheduled upgrades | You plan skew, drain nodes and run the upgrade steps |
| Node provisioning | Autoscaler asks the cloud for a VM | You use PXE, a machine image pipeline or Cluster API with a bare-metal provider |

Two terms in that table need a plain definition. Skew means the allowed version gap between the components. A CSI driver is a plug-in that connects storage to Kubernetes, so pods can ask for a volume by name.

### Deployment models

Before you design anything, decide who runs what. A deployment model is the answer to that question. The table below sets the common models side by side. Read the Cons and Fits columns closely, because they show where each model starts to break down.

| Model | Control plane | Nodes | Pros | Cons | Fits |
|---|---|---|---|---|---|
| Managed (GKE, EKS, AKS, OKE) | Provider operates the API server, etcd and upgrades | You or provider, using node pools | Fast start, HA control plane, integrated identity, load balancers and storage, service levels | Less control over flags, admission and etcd tuning; limits on size and features; provider release cadence; cost; GPU capacity tied to the provider | Cloud-first teams, elastic GPU in hyperscalers |
| Managed on GPU clouds (CoreWeave, Nebius and others) | Provider | GPU nodes, often with InfiniBand fabrics | Direct access to GPU and InfiniBand hardware through the Kubernetes API; capacity built for AI | Provider-specific features; fewer surrounding services; check networking and storage integrations | AI-first workloads that need large GPU pools |
| Self-managed kubeadm or Kubespray | You | You | Full control, runs anywhere (on-premises, colocation), standard Kubernetes | You own HA, etcd, certificates, upgrades and security patches | On-premises DGX or HGX clusters, regulated environments |
| Distributions (RKE2, K3s, Talos, OpenShift) | You, with opinionated tooling | You | Secure defaults, simpler upgrades, integrated tooling | Distribution conventions, licensing, upgrade lag | Teams that want opinionated operations |

Managed services take most of the work away. You can skip most of the bring-up details, and the provider handles the control plane. Still, you need reliable, repeatable ways to create the clusters.

The biggest risk of a managed service is vendor lock-in. Suppose you design around one provider's services, and that provider raises prices or lets quality slip. You may have few ways out. Spreading across several providers helps a little, but each one exposes Kubernetes features in its own way.

Rolling your own gives you every knob. You choose the Kubernetes version, you can reach every flag on the control plane components, and you can work directly with the machines and the static pod manifests written to disk. That power can hurt you if you do not learn the tool well.

Lean toward a managed service when understanding Kubernetes deeply is too much for your team right now, when running a distributed system that the business depends on feels risky, and when the vendor's limits are acceptable. Lean toward rolling your own when vendor restrictions make you uneasy, when you need hardware features the provider does not offer, or when you want to build one platform that works the same on every provider.

A common pattern combines the two. Managed Kubernetes in the cloud handles elastic or secondary capacity. Self-managed or provider-managed bare-metal clusters run the main training fleet. GitOps, which means the cluster state lives in Git and a controller applies it, keeps the two consistent.

### Prebuilt installer or custom automation

Whichever path you choose, automation is the guiding principle. An engineer who runs the same routine steps by hand every week is not spending that time on new work. People also make mistakes, and one wrong step can break a cluster. Spending engineering time up front to automate deployments pays back in saved toil and less troubleshooting later.

A prebuilt installer is a ready-made tool that builds a cluster for you. Kubespray is one, and it runs kubeadm under Ansible. Some commercial installers come with support staff. Even with an installer, you still write some custom automation, for example to connect the cluster to your ticketing tool, identity provider and monitoring.

Building your own installer makes sense only when you have several engineers to spare, engineers with deep Kubernetes experience on staff, and requirements that no installer meets. Start from the platform requirements that your application teams give you. Give those teams early test versions, and keep a tight feedback loop. A platform that nobody tried during the build is a platform that nobody adopts later.

### Bare metal versus virtualized

You may wonder whether a virtual machine layer is needed at all, since containers already do much of the same job. The answer is not necessarily. Kubernetes works well on bare metal and on virtualized hosts. Choose the medium by the problems each technology solves, and by your team's experience with it.

Virtual machines let you clone machines and run several operating systems on one server. You can size resources to each application and change settings without disrupting the server. Upgrading one host does not touch the others on the same hardware. Virtualization adds overhead, though. Latency-sensitive applications may prefer bare metal. Telecom networks at the edge may want to work directly against the hardware.

Kubernetes pushes the point of interaction higher still. An operator sees the machines as a pool of compute. Workloads declare what they need, and the scheduler places them. The underlying computers still matter. Clusters connect to infrastructure at several points. Many use CSI drivers to reach storage systems. Infrastructure management projects can request new hosts and join them to the cluster. Most often, organizations rely on cloud provider integrations, called CPIs, which do extra work such as provisioning load balancers outside the cluster.

Leaving virtualization behind means losing conveniences that Kubernetes does not solve by itself. Success on bare metal brings its own challenges:

- Large nodes. Larger nodes usually run more pods, and with thousands of pods per node, operations get harder. Draining a node for an in-place upgrade can trigger more than a thousand rescheduling events.
- Dynamic scaling. You need new nodes up quickly as workload or traffic changes, and a physical server takes far longer than a virtual machine to arrive.
- Image provisioning. You bake and distribute machine images quickly, so cluster nodes stay as immutable as possible.
- No load balancer API. You must route traffic from outside the cluster to the pod network inside it.
- Less mature storage integration. Getting network-attached storage to pods takes more work.
- Multitenant security. With hypervisors, security-sensitive containers can run on dedicated virtual machines. On bare metal, you isolate tenants with namespaces, policies and sometimes separate clusters.

These challenges can be solved. Load balancer gaps can be handled with projects such as kube-vip or MetalLB, and storage can come from a Ceph cluster. Still, containers are not a new kind of virtualization. In most implementations, they use Linux kernel features to make processes feel isolated from each other on the same host.

Choosing among cloud virtual machines, on-premises virtualization and bare metal comes down to two things. The first is what your workloads need. The second is what your team already knows how to run. If you are weighing Kubernetes as a stand-in for a virtualization stack, first pin down what Kubernetes fixes for you. Learning to run Kubernetes is already a big effort, and changing the infrastructure under it adds effort and risk.

### Compute infrastructure

A Kubernetes cluster needs machines, and managing pools of them is the core job. Early on, you choose the machine types. That means how many cores, how much memory, how much local storage, what grade of network interface, and whether you need specialized devices such as GPUs. The software you plan to run drives these answers.

Consider these machine types:

- etcd machines (optional). Only needed if you run a dedicated etcd cluster. These machines should prioritize disk speed. Never use old spinning disks. Give etcd its own disk, so it does not compete with the operating system or other programs. Keep the machines close on the network, to reduce latency between them.
- Control plane nodes (required). These machines run only control plane components. Use general-purpose machines, sized and numbered for the expected cluster size and your failure tolerance. The scheduler and controller manager each have one active leader at a time, so adding replicas does not raise their capacity. If they starve, give each machine more compute. If you run etcd on these machines, the same etcd considerations apply.
- Worker nodes (required). General-purpose machines that host everything that is not control plane.
- Memory-optimized nodes (optional). For workloads whose memory profile does not suit general-purpose nodes. A general-purpose AWS M5 instance has a ratio of 1 CPU to 4 GiB of memory. A workload that uses 1 CPU to 8 GiB leaves CPU unused on that shape. The R5 instance, at 1 CPU to 8 GiB, fits that workload.
- Compute-optimized nodes (optional). For workloads that fit a compute-heavy shape, such as the C5 instance type at 1 CPU to 2 GiB.
- Specialized hardware nodes (optional). GPUs are the most common request. If machine learning workloads need specialized hardware, add a node pool and target those nodes for those workloads.

### Networking infrastructure

Networking is easy to brush off as an implementation detail, but it can change your deployment model. Design for these elements.

Routability comes first. You almost never want cluster nodes exposed to the public internet. A well-secured jump host, which is a hardened machine you SSH through, is a low-cost way in. The private network raises deeper questions. Storage arrays, internal container registries, CI/CD systems, internal DNS and internal time servers all need connectivity. Your cluster still usually needs some public resources, such as public container registries, even if that path runs through an outbound proxy.

If outbound internet access is out of the question, container images and system packages must reach the cluster another way. Part 10 of this chapter covers that case.

Redundancy is the second element. An availability zone (AZ) is a datacenter with its own power, backup and network connection. Two subnets in one building that share one power supply do not make two AZs. Two separate datacenters close together, joined by a fast link, do. Two AZs is good, and three is better.

Control plane nodes spread across AZs give the cluster a backup for its own management. Your workloads do not depend on the control plane to keep running. A control plane failure leaves running pods alone. What it blocks is change, because you cannot easily create, scale or update anything until it returns. Treat it as a serious incident, but understand that it differs from an outage that customers can see.

Load balancing is the third element. You need a load balancer in front of the Kubernetes API servers. If you can provision one through an API, create and configure it as part of the control plane build. You almost certainly will not expose the API to the public internet. Remote access is usually done through a VPN into the cluster's local network. Publicly exposed workloads need a separate load balancer connected to the cluster's ingress. One ingress load balancer serves most incoming requests, so adding one per workload adds little value. With a dedicated etcd cluster, skip the load balancer between the API servers and etcd, because the API server's etcd client connects to each member directly.

Settle the address ranges, the control plane endpoint and the zone layout before you run `kubeadm init`. These are the choices you cannot easily undo.

### How it fails

1. A cluster is built with no endpoint name for the API. Adding control-plane nodes later means editing certificates and every kubeconfig. Check the endpoint in `kubeadm-config` before the first join, and set it at init.
2. Teams assume a managed-service habit still applies. They expect a cloud load balancer to appear for a Service. On bare metal the Service stays pending until a load balancer tool is installed. Check the Service events, then the load balancer tool.
3. A second availability zone is really the same power feed. One failure takes out every control plane node at once. Check the physical layout, not only the subnets.
4. A bare-metal rebuild takes a day because nothing was written down. Keep the version matrix, address ranges and the bring-up steps in Git, so the next build is a repeat and not a rediscovery.

## 2. Plan the cluster

### Basics before you start

In simple words, planning means choosing the things you cannot easily change later. Address ranges, the API name and the network plugin are three of them. Changing them after the cluster is busy means a rebuild, or at least a long migration.

Two terms appear here. A CIDR is a block of IP addresses, written as a network address and a prefix length, such as `10.244.0.0/16`. The prefix length says how many addresses the block holds. A `/16` holds 65,536 addresses. A subnet is a smaller block carved from a larger one.

A tiny example. Your office network uses `10.0.0.0/24`. You choose the pod network `10.244.0.0/16` and the Service network `10.96.0.0/12`. None of the three blocks overlap. If the pod network overlapped the office network, a packet for a laptop on the office network could be sent into the cluster instead.

### 2.1 Kubernetes version

Use one minor version for `kubeadm`, `kubelet` and `kubectl`. Think of them as three parts of one machine. A mismatched part may still run, but it does not run the way the designers tested it.

The skew policy sets how far apart the parts can be. In recent releases, kubelet may be up to three minor versions older than the API server. kubectl may be one version older or newer. The API server is always the newest part, so you upgrade it first. The details of upgrades are in the operations chapter of this round.

### 2.2 Pod CIDR and Service CIDR

The pod CIDR gives each pod an address. The Service CIDR gives each Service a stable virtual address. A Service address is virtual, which means no machine owns it. The proxy on each node rewrites traffic sent to that address. Those two ranges must not overlap with node networks, VPNs or each other.

Size the pod CIDR for the largest cluster you expect. The control plane gives each node a slice of the pod CIDR, often a `/24` for each node. A `/16` gives 256 slices, so it covers a cluster of up to 256 nodes.

### 2.3 CNI choice

The CNI plugin is the software that gives each pod its network. Three common choices are Calico, Cilium and Flannel. Part 4 explains how to install each one and how to choose. Some CNIs need specific pod CIDRs or kernel features, so check them against the CIDR plan above.

### 2.4 Runtime

Use containerd with the systemd cgroup driver, as covered in Part 3. A cgroup is a Linux feature that limits how much CPU and memory a group of processes may use. The cgroup driver decides who manages those limits. The kubelet and the runtime must agree on the driver, or the node becomes unstable.

### 2.5 Control plane endpoint

Set `--control-plane-endpoint` at init if you will ever add control-plane nodes. The endpoint is the name or address that every node and every client uses to reach the API server. Changing it later is painful, because it is written into many files, including certificates and kubeconfigs.

Use a DNS name that points at a VIP, not a single node's address. A VIP is an address that moves between machines, so the name keeps working when one control-plane node is gone. Part 6 covers the VIP in full.

### 2.6 Identifiers and network ports

Every node needs a unique hostname, MAC address and `product_uuid`. The MAC address is the hardware address of the network card. The `product_uuid` is a machine identifier that the firmware stores, and you can read it from `/sys/class/dmi/id/product_uuid`. These identifiers are how Kubernetes tells two machines apart. Two machines cloned from one image with the same identifiers look like one machine to the cluster.

Each node also needs DNS or `/etc/hosts` entries, so the names resolve. The table lists the ports to open. Each row gives a direction, a port and what uses it.

| Direction | Port | Purpose |
|---|---|---|
| Control plane inbound | 6443 | Kubernetes API, for all clients |
| Control plane inbound | 2379-2380 | etcd, on control-plane nodes only |
| Control plane inbound | 10250 | kubelet API, on the control plane and the node itself |
| Control plane local | 10259, 10257 | scheduler and controller manager, local access |
| Worker inbound | 10250 | kubelet API |
| Worker inbound | 30000-32767 | NodePort Services |
| All nodes | CNI-specific | VXLAN UDP 4789 or 8472, BGP TCP 179, WireGuard UDP 51820, and others |

Only the control plane nodes need the etcd ports. Workers need the kubelet port and the NodePort range, and the CNI row applies to every node. VXLAN is a way to wrap pod traffic inside ordinary network packets. BGP is the routing protocol that some CNIs and load balancers use to announce routes. When a node cannot join, this table is the first place to look.

### 2.7 Settle the plan before you install

Write the plan down. The list below is the minimum set.

- The Kubernetes version, and the version of each tool.
- The pod CIDR and the Service CIDR, checked against every existing network.
- The API name and VIP, and the address each control-plane node will use.
- The CNI you will install, and its required settings.
- The container runtime and its cgroup driver.
- The zone or rack layout, and how many control-plane nodes sit in each one.

Store the plan in Git next to the kubeadm configuration. A plan in a document nobody reads is no plan at all.

### How it fails

1. The pod CIDR overlaps the office VPN. Traffic to a laptop goes into the cluster. Check the routes on a node with `ip route`, and compare them with the plan.
2. The control-plane endpoint is a single node's IP. The first node fails, and no client can reach the API, even though two healthy control-plane nodes still run. Use a DNS name that points at a VIP.
3. Two machines share a `product_uuid` because they came from one template. Both register as one node, and the node flaps between Ready and NotReady. Check each node with `cat /sys/class/dmi/id/product_uuid`.
4. Teams open only the API port and forget the CNI port. Nodes join, but pods on different nodes cannot talk. Check the CNI row of the port table first.

## 3. Prepare every node

### Basics before you start

In simple words, a preparation step is a setting that the kubelet or the network plugin expects to find on the machine. Kubernetes does not set these for you. A node that skips a step can look healthy at first and then fail under load.

Four terms come up here. Swap is disk space the kernel uses as extra memory. A kernel module is a piece of the Linux kernel that you load on demand. A sysctl is a kernel setting you change at runtime, such as a network switch. A bridge is a virtual switch inside the Linux kernel, and pods connect to one.

A tiny example makes the point. You run `swapoff -a` and reboot the node. The kubelet starts. You forget to disable swap in `/etc/fstab`, and the next reboot turns swap back on. The kubelet then refuses to start, and the cause is not obvious. This is why the steps below edit both the running system and the boot settings.

Work through this preparation on each machine, as root or with `sudo`. Use the same steps for control-plane nodes and workers. The names and versions in the commands are examples, so check them against current documentation.

### 3.1 Hostnames, name resolution and time

Give each machine its name, and make the names resolve on every node.

```bash
# 1. Hostnames and name resolution
sudo hostnamectl set-hostname cp1
cat <<EOF | sudo tee -a /etc/hosts
10.0.0.11 cp1
10.0.0.12 cp2
10.0.0.13 cp3
10.0.0.21 w1
10.0.0.22 w2
10.0.0.100 k8s-api.lab.local
EOF

# 2. Time sync (certificates and etcd need accurate clocks)
sudo apt-get update && sudo apt-get install -y chrony && sudo systemctl enable --now chrony
```

The `/etc/hosts` entries work for a lab. A real cluster usually uses a DNS server, and the nodes must use that server too. Time sync matters because certificates have a start and an end date. A certificate that looks "not yet valid" to one node, because its clock runs behind, fails every handshake with that node. etcd also uses timing to decide that a member has failed.

Chrony is a time daemon that keeps the clock synced with time servers. You check it with `chronyc tracking`, which shows the offset from the server, and `chronyc sources`, which lists the servers in use. Part 10 covers time and DNS in more depth.

### 3.2 Disable swap

```bash
# 3. Disable swap (kubelet refuses to start with swap enabled by default)
sudo swapoff -a
sudo sed -i.bak '/\sswap\s/ s/^/#/' /etc/fstab
# (Swap support exists as a feature gate (NodeSwap); keep it off for GPU/ML nodes unless you have a reason.)
```

The first command turns swap off now. The `sed` line comments out the swap entry in `/etc/fstab`, so swap stays off after a reboot. A backup of the file is saved with the `.bak` suffix.

Swap breaks an assumption that Kubernetes depends on. Kubernetes schedules by reserving memory for each pod, and it assumes that the memory it promised is real RAM. A pod can look healthy while the kernel quietly moves its memory to disk. Then latency spikes with no clear cause. Newer Kubernetes releases have a feature gate for swap, named NodeSwap. Keep swap off for GPU and machine learning nodes unless you have a clear reason to turn it on.

### 3.3 Kernel modules

```bash
# 4. Kernel modules
cat <<EOF | sudo tee /etc/modules-load.d/k8s.conf
overlay
br_netfilter
EOF
sudo modprobe overlay && sudo modprobe br_netfilter
```

The `overlay` module provides the union filesystem that container images are built from. A union filesystem stacks several layers into one view. The `br_netfilter` module makes bridged network traffic pass through the iptables rules. The file in `/etc/modules-load.d/` loads both modules at each boot. The `modprobe` line loads them now.

### 3.4 Sysctls

```bash
# 5. Sysctls
cat <<EOF | sudo tee /etc/sysctl.d/99-k8s.conf
net.bridge.bridge-nf-call-iptables  = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward                 = 1
fs.inotify.max_user_watches         = 524288
fs.inotify.max_user_instances       = 8192
vm.max_map_count                    = 262144
EOF
sudo sysctl --system
```

Pod traffic crosses a Linux bridge on its way between containers and the host. By default, the kernel does not send bridged traffic through the iptables rules. The two `bridge-nf-call` sysctls change that. They let iptables see pod traffic, and Services and NetworkPolicy depend on iptables seeing it. The `ip_forward` sysctl lets the node route packets from one interface to another, so a packet can leave a pod and reach another node.

The inotify limits prevent "too many open files" errors for the kubelet and for log shippers on busy nodes. The `vm.max_map_count` value is needed by some search and database workloads, and it is a common reason an operator tunes a node. The file in `/etc/sysctl.d/` keeps the values across reboots, and `sysctl --system` loads all such files now.

### 3.5 Verify cgroups and identifiers

```bash
# 6. Verify cgroup v2 and unique identifiers
stat -fc %T /sys/fs/cgroup           # cgroup2fs
cat /sys/class/dmi/id/product_uuid
ip link show | grep link/ether       # MACs unique across nodes
```

The first command checks the cgroup version. The answer `cgroup2fs` means cgroup v2 is in use. Modern kubelets expect cgroup v2, and a node on the old version needs extra attention. The second command prints the `product_uuid`. The third lists the MAC addresses of the network cards. Compare these values on every node. They must differ from each other.

### 3.6 Firewall

```bash
# 7. Firewall: either allow the ports above or disable ufw/firewalld in a lab
sudo ufw disable 2>/dev/null || true
```

In a lab, the simplest path is to turn the host firewall off. In production, leave the firewall on and open the ports from the table in Part 2. A host firewall that silently drops traffic is one of the most common reasons a worker never joins. Check the rules with the firewall tool your distribution uses before you blame the cluster.

### 3.7 Container runtime (containerd)

The runtime is the piece that actually starts containers. The kubelet does not start containers itself. It asks the runtime through a standard interface called CRI, the Container Runtime Interface. Install the runtime, switch it to the systemd cgroup driver, and point `crictl` at its socket. The crictl tool is a debugging tool that talks to the same socket, so you can see what the runtime sees.

```bash
sudo apt-get install -y containerd             # or from Docker's repo for newer versions
sudo mkdir -p /etc/containerd
containerd config default | sudo tee /etc/containerd/config.toml >/dev/null
sudo sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
# Optionally set sandbox_image to your mirror, e.g. registry.k8s.io/pause:3.9
sudo systemctl enable containerd && sudo systemctl restart containerd
sudo crictl config --set runtime-endpoint=unix:///run/containerd/containerd.sock
```

The `sed` line is the one that matters most. It changes `SystemdCgroup` from `false` to `true`, so containerd hands resource limits to systemd. systemd is the init system on most Linux distributions, and the kubelet uses it too. If the two disagree, you get a node that runs, but whose resource accounting is split between two managers. That split shows up later as strange memory numbers and as restarts that do not match the limits you set.

The sandbox image is the small pause container that holds each pod's network namespace. A network namespace is a private copy of the network stack for one group of processes. Pointing the sandbox image at a mirror matters in an air-gapped install, covered in Part 10.

To check the runtime, run `sudo crictl info`. It prints the runtime status and the configuration it loaded. Look for `SystemdCgroup` set to true in the output, and for a ready status on the runtime.

### 3.8 Kubernetes packages and version holds

Install the three Kubernetes packages from the official repository. Then pin them, so an ordinary system update cannot move the cluster to a new version without you choosing to.

```bash
sudo apt-get install -y apt-transport-https ca-certificates curl gpg
sudo mkdir -p -m 755 /etc/apt/keyrings
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.30/deb/Release.key | sudo gpg --dearmor -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg
echo 'deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v1.30/deb/ /' | sudo tee /etc/apt/sources.list.d/kubernetes.list
sudo apt-get update
sudo apt-get install -y kubelet kubeadm kubectl
sudo apt-mark hold kubelet kubeadm kubectl      # prevent surprise upgrades (upgrades are deliberate, see the operations chapter)
sudo systemctl enable --now kubelet              # it will crash-loop until kubeadm init/join provides config: expected
```

Picture a Friday night security patch that quietly upgrades kubelet on one node. On Monday, that node speaks a different version from the rest of the cluster. The hold command stops that from happening. Check the holds with `apt-mark showhold`.

Match the repository minor version to the one you intend to run, because the URL includes it. The old `apt.kubernetes.io` repositories are deprecated. The kubelet crash-loops right after you install it, and that is normal. It waits for a configuration file that only `kubeadm init` or `kubeadm join` creates. If you see restarts before you have run either command, you are seeing the expected state.

### 3.9 What to install on each machine

Start with the operating system. Pick a Linux distribution that the community commonly runs Kubernetes on and tests against. Ubuntu, RHEL and its clones are common picks. A distribution built for containers, such as Flatcar Container Linux, is designed for this job and needs less maintenance. Enterprise support for another distribution also works, as long as you invest time in testing it.

Next, you need a container runtime, such as containerd. When you run containers, you must have one.

Then comes the kubelet, the agent that connects Kubernetes to the containers it runs. You install it on each machine as a normal program on the host. Some people run the kubelet inside a container. That only complicates things, so avoid it. Put the kubelet on the host and run everything else in containers.

So far you have an operating system, a container runtime and an agent that talks to that runtime. The kubelet can start containers, but without a control plane it does not know which pods to run. This is where kubeadm and static pods come in. kubeadm is widely adopted and runs in many enterprise production systems. It is a command-line program that writes the static pod manifests needed to bring Kubernetes up. The kubelet watches a directory on the host and runs any pod manifest it finds there. kubeadm configures the kubelet and places the manifests. That bootstraps the core control plane components: etcd, the API server, the scheduler and the controller manager.

After that, the kubelet takes further instructions from pod objects submitted to the API. kubeadm also generates bootstrap tokens, which let you join other nodes to the new cluster securely.

Last, you need a way to automate these steps. Some teams use the Cluster API project, which uses custom resources and controllers for this job. Many teams use a short script or a configuration management tool that calls kubeadm. Its main job is to run kubeadm with the right settings. When a machine boots, arguments tell that tool how to bootstrap Kubernetes. The tool needs to know whether to create a new cluster with `kubeadm init` or join an existing one with `kubeadm join`.

The bootstrap token needs a safe home. Store it in a secret store, and fetch it at join time. Tokens make sure only approved machines join your cluster, so handle them with care.

### 3.10 Static pods and the control plane

The static manifests used to start a cluster should include the essential control plane components: etcd, the API server, the scheduler and the controller manager. A static pod is a pod that the kubelet runs from a file on disk, and not from the API. Custom static pods are allowed, but keep that list short. Include only pods that must run before the API is up. Anything that can wait for the API should be installed through it.

The reason is management. A pod created from a static manifest can be managed only by editing that file on the machine's disk. That is much harder to automate than an object you can change through the API.

With kubeadm, which is strongly recommended, the static manifests for the control plane, etcd included, are created when a control-plane node is initialized with `kubeadm init`. Pass any flags you need for these components through a kubeadm config file. The bootstrap tool can write a templated config file for you.

Avoid editing the static pod manifests directly through your bootstrap tool. If you really need to, you can split manifest creation and cluster initialization into separate kubeadm steps, which gives you a chance to inject a change. Do that only when the change matters and cannot be expressed in the kubeadm config. A simpler bootstrap is more robust, faster, and less likely to break with Kubernetes version upgrades.

kubeadm also generates self-signed certificates for the connections between control plane components. A self-signed certificate is one that the cluster's own CA signs, not a public authority. Leave those alone. If your security rules demand your corporate CA as the source of trust, you can use it, but you must then be able to automate getting the intermediate authority. The self-signed CA is valid only for the control plane of a single cluster.

### How it fails

1. A node reboots and the kubelet refuses to start, because swap came back. The running system was fixed, but `/etc/fstab` was not. Check `swapon --show` and the fstab entry.
2. Pods can reach each other on one node, but Services fail. The bridge sysctl was never set. Check `sysctl net.bridge.bridge-nf-call-iptables`, and load the modules.
3. A security update upgrades kubelet on one worker. The worker reports a version the rest of the cluster does not match. Check `apt-mark showhold`, and check the kubelet version on each node with `kubectl get nodes -o wide`.
4. containerd runs with the default cgroup driver, so the kubelet and the runtime disagree. Resource numbers look wrong, and the kubelet logs a cgroup mismatch. Check `SystemdCgroup` in the containerd config.
5. A node is cloned from a template, and the clone keeps the same machine ID. The cluster sees one machine where there should be two. Check the identifiers in section 3.5 on each node.

## 4. Initialise the first control plane and install a CNI

### Basics before you start

In simple words, `kubeadm init` is the command that creates a new cluster on the first control-plane machine. It creates the keys, the configuration files and the control plane components, in a fixed order. Then it prints the commands you need next.

A tiny example makes the order clear. The API server needs a certificate before it can start. The certificate needs a certificate authority first. The kubelet can start the API server only after it has the manifest for it. Each step depends on the one before it.

The network plugin is a separate step. After init, the control plane runs, but the nodes have no network yet. The node reports NotReady until the plugin is installed. That is expected, and you fix it in section 4.5.

### 4.1 The kubeadm configuration file

Put the choices in a configuration file. That makes each one explicit, and you can review the file and store it in Git. A command-line flag disappears once the shell closes. A file stays, and the next person can read it.

```yaml
# kubeadm-config.yaml
apiVersion: kubeadm.k8s.io/v1beta4
kind: InitConfiguration
localAPIEndpoint:
  advertiseAddress: 10.0.0.11
  bindPort: 6443
nodeRegistration:
  criSocket: unix:///run/containerd/containerd.sock
  name: cp1
  kubeletExtraArgs:
    - name: node-ip
      value: 10.0.0.11
---
apiVersion: kubeadm.k8s.io/v1beta4
kind: ClusterConfiguration
kubernetesVersion: v1.30.4
clusterName: lab
controlPlaneEndpoint: "k8s-api.lab.local:6443"     # use cp1:6443 for a single control plane you won't expand
networking:
  podSubnet: 10.244.0.0/16
  serviceSubnet: 10.96.0.0/12
  dnsDomain: cluster.local
apiServer:
  certSANs: ["k8s-api.lab.local", "10.0.0.100", "10.0.0.11"]
  extraArgs:
    - name: audit-log-path
      value: /var/log/kubernetes/audit.log
etcd:
  local:
    dataDir: /var/lib/etcd
---
apiVersion: kubelet.config.k8s.io/v1beta1
kind: KubeletConfiguration
cgroupDriver: systemd
serverTLSBootstrap: true             # kubelet serving certs via CSR (approve them; see the certificate section of the operations chapter)
```

Read the file from top to bottom. The first document describes this one machine. It names the address the API server listens on and the runtime socket the kubelet should use. A socket is a special file that programs use to talk to each other on the same machine.

The second document describes the whole cluster. It sets the version to install, the name of the cluster, and the endpoint everyone will use to reach the API. It also sets the two address ranges from Part 2, and it adds the names and addresses the API certificate must cover. The `certSANs` list matters later. A subject alternative name (SAN) is a name or address that a certificate is valid for. A client that connects by a name the certificate does not list gets a TLS error. TLS is the encryption that protects the connection.

The third document configures the kubelet itself. The systemd cgroup driver and the serving certificate settings match the runtime you prepared in Part 3.

One version note matters here. The `v1beta4` format of the kubeadm configuration needs a recent kubeadm release, which is 1.31 or later as far as this chapter knows. The file above pins Kubernetes 1.30.4. If you pin 1.30, use the `v1beta3` format instead. In that format, `kubeletExtraArgs` is a map of key and value pairs, not a list of name and value pairs. Check the kubeadm release notes for your version before you copy the file.

### 4.2 Run kubeadm init

Pull the control-plane images first, then run `kubeadm init` against the file and log its output. Pulling first means the init step does not stall on a slow download halfway through. The logged output is the record of what happened if something fails later. The last lines copy the admin kubeconfig into your home directory, so `kubectl` can reach the cluster as your user.

```bash
sudo kubeadm config images pull --config kubeadm-config.yaml        # pre-pull control-plane images
sudo kubeadm init --config kubeadm-config.yaml --upload-certs 2>&1 | tee kubeadm-init.log
mkdir -p $HOME/.kube
sudo cp -i /etc/kubernetes/admin.conf $HOME/.kube/config && sudo chown $(id -u):$(id -g) $HOME/.kube/config
kubectl get nodes         # cp1 NotReady until a CNI is installed
```

On a fresh install, `kubectl get nodes` shows cp1 as NotReady. That is expected until you install a CNI. The node is running, and the API answers, but the node has no network yet, so it reports itself as not ready. If you see NotReady and nothing else, you are on track. If you see anything about a failed init, go to the troubleshooting guide in Part 13 before you try again.

The `--upload-certs` flag stores the control-plane keys in the cluster for a short time, so other control-plane nodes can join. The output prints a certificate key for that purpose. Keep it safe, because it expires after two hours.

### 4.3 What kubeadm init did, phase by phase

Think of `kubeadm init` as a set of workers building a house in a fixed order. Each phase depends on the one before it. You cannot write the static pod manifests before the certificates exist, and the certificates are useless until the kubelet can run them.

| Phase | Result |
|---|---|
| `preflight` | Checks: root, ports free, swap off, runtime reachable, kernel modules, cgroup driver |
| `certs` | Cluster CA, API server serving cert (with SANs), kubelet client, front-proxy CA and cert, etcd CA, server and peer certs, service-account key pair in `/etc/kubernetes/pki` (leaf certs valid 1 year by default, CA 10 years) |
| `kubeconfig` | `admin.conf`, `super-admin.conf`, `kubelet.conf`, `controller-manager.conf` and `scheduler.conf` in `/etc/kubernetes` |
| `kubelet-start` | Writes `/var/lib/kubelet/config.yaml` and flags, and starts the kubelet |
| `control-plane` | Writes static pod manifests `kube-apiserver.yaml`, `kube-controller-manager.yaml` and `kube-scheduler.yaml` in `/etc/kubernetes/manifests`; the kubelet runs them |
| `etcd` | Static pod manifest for the local etcd member |
| `upload-config` and `upload-certs` | Stores the ClusterConfiguration in a ConfigMap (`kube-system/kubeadm-config`). Optionally encrypts the control-plane certs in a Secret for joining other control-plane nodes (valid 2 hours) |
| `mark-control-plane` | Labels the node `node-role.kubernetes.io/control-plane` and taints it `NoSchedule` |
| `bootstrap-token` | Creates a bootstrap token Secret for workers to join, and the RBAC rules for TLS bootstrapping and CSR auto-approval |
| `addon` | Installs CoreDNS (a Deployment) and kube-proxy (a DaemonSet) |

Some terms in that table need a plain definition. A CA, or certificate authority, is the key that signs other certificates. A front-proxy CA signs the certificates used when the API server talks to extension servers. A DaemonSet runs one copy of a pod on every node. A Deployment runs a set number of copies anywhere in the cluster.

Two numbers in that table are worth remembering. Leaf certificates last one year by default, while the CA lasts ten years. The uploaded control-plane certificates expire after two hours. The two lifetimes differ for a reason. The CA is the root of trust, so it changes rarely. Leaf certificates go to individual components, so they expire sooner and get renewed more often. The two-hour window is a security choice. The control-plane keys sit in a Secret only as long as you need them to join a second control-plane node. Certificate renewal is covered in the operations chapter of this round.

### 4.4 Look at what init produced

Look at what `kubeadm init` produced before you move on. The first command lists the files. The second shows the flags the API server was started with. The third checks certificate expiry, and the last two show the configuration that kubeadm stored in the cluster.

```bash
ls /etc/kubernetes /etc/kubernetes/manifests /etc/kubernetes/pki
sudo cat /etc/kubernetes/manifests/kube-apiserver.yaml | head -60       # flags: authorization-mode, admission plugins, etcd servers, certs
sudo kubeadm certs check-expiration
kubectl -n kube-system get pods -o wide
kubectl -n kube-system get cm kubeadm-config -o yaml | head -40
kubectl -n kube-system get cm kubelet-config -o yaml | head -30
```

The `check-expiration` command prints the date each certificate expires. Write that date down on day one. It is the first date you will need in a year.

Keep `kubeadm-config.yaml` under version control, so you can review the choices later.

### 4.5 Install a CNI

After init, cp1 is up but still reports NotReady. The missing piece is the network plugin. Think of it as building roads after the houses are finished. The houses exist, but nothing can move between them yet. Nodes stay NotReady until a CNI configures `/etc/cni/net.d`. That directory holds the configuration files the kubelet reads to set up pod networks.

This example uses Calico, which is operator-based. An operator is a controller that manages another piece of software for you. The Calico operator installs and updates the rest of Calico.

```bash
kubectl create -f https://raw.githubusercontent.com/projectcalico/calico/v3.28.0/manifests/tigera-operator.yaml
cat <<EOF | kubectl create -f -
apiVersion: operator.tigera.io/v1
kind: Installation
metadata: { name: default }
spec:
  calicoNetwork:
    ipPools:
      - blockSize: 26
        cidr: 10.244.0.0/16
        encapsulation: VXLANCrossSubnet
        natOutgoing: Enabled
        nodeSelector: all()
EOF
kubectl get pods -A -w          # wait for calico-system and coredns Running
kubectl get nodes               # cp1 Ready
```

The first command installs the Calico operator. The second creates an `Installation` object. That object carries the pod pool, and the pool must match the `podSubnet` you set in the init file. If the two differ, pods receive addresses that the routing does not know about. The `-w` flag on the third command keeps the watch open, so you see each system pod reach Running. When the node turns Ready, the network path is working.

The `blockSize` value sets how many pod addresses each node gets from the pool. A block size of 26 gives each node 64 addresses. The `VXLANCrossSubnet` setting wraps traffic in VXLAN only when it crosses a subnet boundary. That keeps traffic on one subnet unwrapped and fast.

### 4.6 Choosing a CNI: Calico, Cilium or Flannel

All three CNIs give pods addresses and move traffic between nodes. They differ in what else they do. Pick the one your team can operate and verify.

| CNI | How it works | Strengths | Limits |
|---|---|---|---|
| Calico | Routing with BGP or VXLAN, managed by an operator in this example | Mature, supports NetworkPolicy, common in enterprises | More moving parts to understand; BGP setup needs network knowledge |
| Cilium | Uses eBPF, which is a way to run small programs inside the Linux kernel | Strong observability, can replace kube-proxy, supports NetworkPolicy | Newer kernel features are needed; the CLI and Helm values change between releases |
| Flannel | Simple overlay network, usually VXLAN | Easy to install and understand, good for labs | Does not enforce NetworkPolicy on its own |

If you choose Cilium instead, install it with `cilium install --set ipam.operator.clusterPoolIPv4PodCIDRList=10.244.0.0/16`, and optionally replace kube-proxy at the same time. Then verify the network with `cilium connectivity test`, or by having two pods ping each other across nodes. The exact flags can change between Cilium releases, so check the current install guide before you run it.

For Flannel, apply its manifest from the project repository. Its default pod network is `10.244.0.0/16`, which matches the plan in this chapter. Flannel alone does not enforce NetworkPolicy, so pick Calico or Cilium if you need those rules.

Verification is not a formality. A CNI can report success and still drop traffic between nodes. A test that crosses a node boundary is the only real proof. Run a pod on each of two nodes, and ping one from the other. If the ping works within a node but not across nodes, check the overlay port in the table in Part 2 and the MTU, which is the largest packet size the network accepts.

Wait until cp1 reports Ready and the system pods are running before you go on.

### How it fails

1. The pod pool in the CNI does not match the pod CIDR in the init file. Pods get addresses that the routes do not know. Compare the `cidr` in the Installation object with `podSubnet` in the kubeadm config.
2. The CNI pods crash, and the node stays NotReady. Read the logs of the CNI pods on that node, and check that `/etc/cni/net.d` has a file.
3. kubeadm init succeeds, but the operator never reaches Ready, because the image pull is blocked by a firewall. Check the pod events for `ErrImagePull`, and check the outbound rules.
4. Someone runs kubeadm init with the default address range, and the range overlaps a VPN. The cluster works in the lab and fails in the office. Check the routes on a node with `ip route` before you install the CNI.

## 5. Join workers and verify the cluster

### Basics before you start

In simple words, joining means a new machine asks the cluster for an identity, and then the cluster accepts it as a node. A token is a short secret that lets a machine start that conversation. A CA hash is a fingerprint of the cluster's root certificate. It lets the new machine check that it is talking to the real cluster.

A tiny example. You give a new worker a one-time invitation and the fingerprint of the building's front door. The worker checks the fingerprint, then hands over the invitation. If the fingerprint does not match, the worker stops, because the door it reached might belong to someone else.

Verification comes after the join. You run a short set of checks that cover nodes, system pods, DNS and networking. Each check tests a different layer, so a failure in one points you at one part of the stack.

### 5.1 Create the join command

On cp1, create a join command. The token is valid for 24 hours by default.

```bash
kubeadm token create --print-join-command
# or build it: token + CA cert hash
openssl x509 -pubkey -in /etc/kubernetes/pki/ca.crt | openssl rsa -pubin -outform der 2>/dev/null | openssl dgst -sha256 -hex | sed 's/^.* //'
```

The first command is the normal route. It prints a complete join command, token and hash included. The second shows how the hash is built, from the public key of the cluster CA. You use it when you need to rebuild the hash by hand, for example when you want to check a join command someone gave you.

### 5.2 Join a worker

On each worker, run the join after finishing the preparation in Part 3.

```bash
sudo kubeadm join k8s-api.lab.local:6443 --token abcdef.0123456789abcdef \
  --discovery-token-ca-cert-hash sha256:<hash> --node-name w1
```

You can also put the same settings in a join configuration file, which is repeatable. It holds `discovery.bootstrapToken`, `nodeRegistration` and `kubeletExtraArgs`. The `--discovery-token-ca-cert-hash` flag pins the cluster CA. That stops a worker from joining a rogue API server. Without the pin, an attacker who sits between the worker and the real endpoint could present a fake API server and collect the token.

### 5.3 How the worker gets its identity

Here is what happens next. The kubelet performs TLS bootstrapping. In plain words, it uses the invitation to ask the cluster for its own identity. It uses the bootstrap token to submit a certificate signing request (CSR) for a client certificate. A CSR is a formal request for a signed certificate. The controller manager's CSR approver signs it. Then the kubelet writes `/etc/kubernetes/kubelet.conf` and registers the Node object. From that point on, the node has its own identity and no longer needs the shared invitation.

Serving certificates are different. With `serverTLSBootstrap: true`, the kubelet serving CSRs need manual approval, using `kubectl get csr` and `kubectl certificate approve <name>`. Without that approval, `kubectl logs` and `kubectl exec` fail certificate verification. This is the step people forget. The node joins and reports Ready, so everything looks fine until someone tries to read a log.

```bash
kubectl get nodes -o wide
kubectl label node w1 node-role.kubernetes.io/worker=
kubectl get csr
```

The first command confirms that the worker is registered and shows its internal address. The second gives it a worker role label, so `kubectl get nodes` shows the role in a column. The third lists the certificate requests. Any serving request that is still pending needs the approval step above.

Approve the serving certificate requests and label each worker before you consider the join done.

### 5.4 Verify the cluster

Before you call the cluster finished, run a set of checks that cover nodes, system pods, DNS and networking. The commands below deploy a small test workload and then probe it from several angles.

```bash
kubectl get nodes -o wide
kubectl get pods -A
kubectl get --raw='/readyz?verbose'
kubectl run nginx --image=nginx:1.27 --port=80
kubectl expose pod nginx --port=80 --type=NodePort
kubectl get svc nginx
curl http://<any-node-ip>:<nodeport>
kubectl create deployment web --image=nginx:1.27 --replicas=4
kubectl get pods -o wide                                   # spread across workers
kubectl run -it --rm dns --image=busybox:1.36 --restart=Never -- nslookup kubernetes.default
kubectl run -it --rm net --image=nicolaka/netshoot --restart=Never -- curl -s web.default.svc.cluster.local
kubectl top nodes                                          # needs metrics-server (installed in section 5.8)
```

Start with the first three lines. They ask whether each node is Ready, whether every system pod runs, and whether the API server reports itself healthy. The next block tests the data path. A pod runs, a Service exposes it on a node port, and you reach it from outside the cluster. The deployment spreads four replicas across the workers, so the wide output shows whether the scheduler used more than one node.

The DNS check runs a throwaway pod that asks the cluster to resolve `kubernetes.default`. The netshoot check does the same for a Service name, and it proves that the request leaves one pod and reaches another. The `--rm` flag deletes the pod when it ends. The last line depends on metrics-server.

Turn these checks into a smoke test you can rerun. A smoke test is a quick check that the basics work. Use this list: all nodes Ready; all kube-system pods Running; DNS resolves; pod-to-pod works across nodes; the Service ClusterIP and NodePort answer; and a PVC binds, after you install a storage provisioner. Rerun the set after every change, because a change that breaks DNS will not announce itself.

### 5.5 Everyday kubectl workflows

Once `$HOME/.kube/config` is in place, four kubectl workflows save time on a new cluster. You can skip them, but you will type the long form many times if you do.

Contexts save a default namespace. Instead of typing `--namespace` on every command, save a context that binds one, and then switch to it.

```bash
kubectl config set-context my-context --namespace=mystuff
kubectl config use-context my-context
```

kubectl apply stores the previous declarative configuration in the `kubectl.kubernetes.io/last-applied-configuration` annotation on each object. It uses that record to compute three-way merges on future applies. A three-way merge compares the old file, the new file and the live object. You can inspect or change that recorded state directly.

```bash
kubectl apply -f myobj.yaml view-last-applied
kubectl apply -f myobj.yaml edit-last-applied
kubectl apply -f myobj.yaml set-last-applied
```

Attaching to a running container process is different from running a command in it. A minimal container may have no `/bin/sh` or `bash` for `kubectl exec` to use. In that case, `kubectl attach -it <pod-name>` attaches your terminal to PID 1's standard input and output. PID 1 is the first process in the container. Think of it as `kubectl logs -f` plus the ability to type input.

Bash tab completion helps with long resource names. Install the `bash-completion` package first, with `apt-get install bash-completion`, `yum install bash-completion` or `brew install bash-completion`. Then enable completion for the current shell, or save it in your `.bashrc`.

```bash
source <(kubectl completion bash)
echo "source <(kubectl completion bash)" >> ${HOME}/.bashrc
```

Pick the context you will use for the rest of the lab, and switch to it before you run more commands.

### 5.6 Deleting objects

Suppose you applied a test manifest last week and now want the cluster clean again. You can remove what it created by pointing kubectl at the same file. The object's type comes from the file, so you do not repeat it. You can also delete by resource type and name.

```bash
kubectl delete -f obj.yaml
kubectl delete <resource-name> <obj-name>
```

Be careful with this command. kubectl does not ask you to confirm a deletion. Once you issue the command, the object is deleted, and there is no undo. Check the name before you press Enter, and when you are unsure, run `kubectl get` on the same name first.

### 5.7 Graphical and editor tools

Not everyone wants to work only in a terminal. Plug-ins for several editors connect Kubernetes to the editor you already use. Managed Kubernetes services also offer a web console. Open source dashboards exist too, including Rancher and Headlamp. Keep kubectl in your toolkit as well. A dashboard shows you the cluster quickly. The command line is the tool you can script, repeat and paste into a runbook.

### 5.8 Day-one add-ons

A fresh cluster can schedule pods and serve traffic, but it cannot yet show its own health, store data or accept outside traffic on a real address. Those features come from add-ons. Think of them as furniture delivered after the house is built. The house works without them, and it is much harder to live in without them.

```bash
# metrics-server (kubectl top, HPA); on kubeadm labs add --kubelet-insecure-tls only if you did not approve kubelet serving CSRs
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
# a storage provisioner for labs (local-path); production uses CSI (Part 8)
kubectl apply -f https://raw.githubusercontent.com/rancher/local-path-provisioner/v0.0.28/deploy/local-path-storage.yaml
kubectl patch storageclass local-path -p '{"metadata":{"annotations":{"storageclass.kubernetes.io/is-default-class":"true"}}}'
# ingress controller + load balancer for bare metal: MetalLB (L2 or BGP) + ingress-nginx (Part 7)
```

The first command installs metrics-server, which gives `kubectl top` and the autoscaler the numbers they need. The `--kubelet-insecure-tls` flag skips the check on the kubelet certificate. Use it only in a lab, and only if you have not approved the serving CSRs.

The local-path provisioner creates a volume on the node's own disk when a claim asks for one. That is fine for a lab, because the data stays on one machine. The patch makes that provisioner the default, so claims without an explicit class still bind. The last line is a reminder. A bare-metal cluster has no cloud load balancer to hand out an address, so you need MetalLB or a similar tool.

Commit the manifests and values to Git, and reconcile them with GitOps, rather than applying them by hand. A manifest in Git can be reviewed, repeated and rebuilt. A command typed once into a terminal cannot.

### 5.9 How add-ons get installed

Once kubeadm finishes, the cluster is still not a production platform. Add-ons turn a raw Kubernetes cluster into a platform that people can use. Plan add-ons as part of the deployment model. Manage and version them together with the cluster, and treat Kubernetes plus its add-ons as one package that is tested and released together. Components depend on each other's versions and settings, so the set moves as a unit.

Kubeadm installs the required add-ons that the conformance tests need. Those include cluster DNS and kube-proxy, which implements Kubernetes Service resources. A conformance test is a suite that checks a cluster behaves the way the Kubernetes specification says. Many more critical components must be installed after kubeadm finishes. The most obvious is a CNI plugin, since a cluster is not much use without a pod network.

There are three common ways to install add-ons. A continuous delivery pipeline built on a tool such as Jenkins can run the installation steps when a new cluster is created. An operator extends the API with custom resources that define the add-ons and their versions, and a controller installs them from the spec. GitOps stores the add-on definitions in Git, and a controller applies them to the cluster.

The operator approach gives a central source of truth, and it keeps managing the add-ons after the install is done. The drawback is the complexity of building and maintaining that software. Take on that complexity only if you will use it for day-two upgrades and ongoing management. Otherwise, stick with the tools your team knows.

### How it fails

1. The join token expired after 24 hours. The join fails with a message about an invalid token. Create a new token with `kubeadm token create --print-join-command`.
2. The CA hash is wrong, or the endpoint name does not resolve. The join stops with a message about the identity of the API server. Check the hash with the openssl command in section 5.1, and check the name with `getent hosts k8s-api.lab.local`.
3. The worker joins and shows Ready, but `kubectl logs` fails for every pod on it. The serving CSRs were never approved. Run `kubectl get csr` and approve the pending requests.
4. The smoke test passes on one node, and cross-node pod traffic fails. The CNI overlay port is blocked, or the MTU is wrong. Check the port table in Part 2.
5. A DNS check fails, and everything else passes. CoreDNS is stuck Pending or crash-looping. Check the CoreDNS pods and the node's resolver setup in Part 10.

## 6. High availability control plane and adding a control-plane node

### Basics before you start

In simple words, high availability (HA) means the cluster keeps working when one machine fails. A single control-plane node is a single point of failure. If it dies, nobody can change the cluster until it returns.

HA needs two things. The first is a stable API address, so clients keep using one name even when the machine behind it changes. The second is three control-plane nodes, so etcd can keep a majority when one node fails.

A quorum is the majority of etcd members that must agree before the cluster can change. With three members, a majority is two, so one failure is survivable. With two members, a majority is still two, so a single failure breaks quorum. Two nodes are worse than one, because they cost more and still fail on the same single failure.

A tiny example. Three board members vote on a decision. If one is away, the other two still have a majority. If two are away, the decision stops. Three is the smallest group that survives one absence, and it is why the cluster uses an odd number.

### 6.1 Stacked and external etcd

There are two ways to place etcd. In a stacked topology, etcd runs on the same machines as the control plane. In an external topology, etcd runs on its own machines, and the control plane connects to it.

| Topology | How it looks | Pros | Cons |
|---|---|---|---|
| Stacked etcd | Three control-plane nodes, each running an API server and an etcd member | Fewer machines; kubeadm manages it for you; simple to learn | A failed control-plane node removes an etcd member as well; etcd competes for resources with the API server |
| External etcd | Three control-plane nodes and three separate etcd machines | etcd is isolated; control-plane failures and etcd failures are separate | Six machines to build and monitor; more certificates to manage |

Common Kubernetes guidance gives the same rule of thumb. Colocated etcd is fine for a small cluster. Once a cluster grows past about 50 worker nodes, consider dedicated etcd machines. Past about 200 worker nodes, plan for dedicated etcd from the start. Give etcd fast local disks and low-latency links. Never put a load balancer between the API server and etcd, because the API server's etcd client connects to each member directly.

This chapter builds the stacked topology, because kubeadm handles it and it teaches the most.

### 6.2 The API VIP with kube-vip

A VIP is one address that moves between machines. kube-vip is a small program that holds that address. It runs as a static pod on each control-plane node, and the nodes elect one owner for the address at a time. The owner answers for the VIP. If the owner fails, another node takes over. The commands below generate the manifest on the first node.

```bash
# On cp1, before kubeadm init (or after, with a fixed IP), generate the manifest:
export VIP=10.0.0.100 INTERFACE=eth0
sudo ctr image pull ghcr.io/kube-vip/kube-vip:v0.8.0
sudo ctr run --rm --net-host ghcr.io/kube-vip/kube-vip:v0.8.0 vip /kube-vip manifest pod \
  --interface $INTERFACE --address $VIP --controlplane --arp --leaderElection | sudo tee /etc/kubernetes/manifests/kube-vip.yaml
```

The first line sets the VIP and the network interface. The `ctr` tool is the low-level client for containerd, and it pulls the image and runs the manifest generator. The output is a static pod file, which goes into the manifests directory where the kubelet looks for it. The `--arp` flag makes the owner answer ARP requests. ARP is the way a machine on a local network finds the hardware address that owns an IP. The `--leaderElection` flag makes the nodes agree on one owner through a lock in the cluster.

Note that kube-vip on kubeadm 1.29 and later needs a workaround during the first init, because the admin kubeconfig lacks a permission that kube-vip requests at start. The workaround uses the `super-admin.conf` file that kubeadm writes. Follow the project's current documentation for the exact steps, because the details change between releases.

### 6.3 The API VIP with HAProxy and keepalived

HAProxy with keepalived is the classic alternative. HAProxy is a load balancer that forwards connections to healthy API servers. keepalived is a daemon that moves the VIP between machines using the VRRP protocol. VRRP is a standard for sharing one address between routers or servers. You can run HAProxy and keepalived on dedicated machines or on the control-plane nodes. Cloud-hosted virtual machines can use the cloud's own load balancer instead.

The difference from kube-vip is where the work happens. kube-vip keeps the VIP alive, and the API servers answer directly. HAProxy adds a layer that checks each API server and sends traffic only to healthy ones. Choose the one your team can operate. Either way, the VIP name goes into `controlPlaneEndpoint`.

### 6.4 Join additional control-plane nodes

Join the other two control-plane nodes with a certificate key from the init, or create a new key. The certificate key is the password that unlocks the shared control-plane secrets. Those secrets include the CA keys that the new node needs in order to issue its own certificates. That is why the key expires. It is valid only for a short window, so a leaked key stops working quickly.

```bash
# From cp1, output of kubeadm init --upload-certs included a certificate key; or regenerate:
sudo kubeadm init phase upload-certs --upload-certs        # prints a new certificate key
kubeadm token create --print-join-command                  # base join command

# On cp2 and cp3 (prepared like all nodes):
sudo kubeadm join k8s-api.lab.local:6443 --token <t> --discovery-token-ca-cert-hash sha256:<h> \
  --control-plane --certificate-key <key> --apiserver-advertise-address 10.0.0.12
```

The first command creates a new certificate key on cp1. The second prints a join command with a fresh token. On cp2 and cp3, the `--control-plane` flag tells kubeadm to build the components, not only the kubelet. The `--apiserver-advertise-address` flag sets the address this node's API server listens on, which must be the node's own address, not the VIP.

### 6.5 Verify etcd membership and API availability

Verify etcd membership and API availability with the commands below. The last comment describes a failover test you can run.

```bash
kubectl get nodes
kubectl -n kube-system get pods -l component=etcd -o wide
kubectl -n kube-system exec etcd-cp1 -- etcdctl --endpoints=https://127.0.0.1:2379 \
  --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/peer.crt --key=/etc/kubernetes/pki/etcd/peer.key \
  member list -w table
# failover test: power off cp1 and run `kubectl get nodes` against the VIP; the VIP should move; leader election elects new scheduler/controller leaders (kubectl get lease -n kube-system)
```

The first command shows the nodes. The second lists the etcd pods. The third asks etcd itself who its members are. It uses the peer certificate, which is the certificate the members use to talk to each other. The member list should show three members, all started. The failover test checks the VIP and the leader election. When you power off cp1, the VIP should move to another node, and the scheduler and controller manager leaders should move too. The lease objects in `kube-system` show who holds each leader role.

### 6.6 Running HA day to day

Keep an odd number of control-plane nodes. The reason is quorum. Spread the nodes across failure domains, meaning separate racks, power feeds or zones. Back up etcd on a schedule, as covered in the operations chapter.

When an etcd member fails, replace it. The steps are to remove the dead member from etcd, delete its Node object, provision a fresh host, and join it as a control-plane node. The order matters for quorum. Confirm the healthy members first, and only then change membership.

Control-plane nodes carry a `NoSchedule` taint. That taint keeps ordinary workloads off the control plane, so the control plane has the room it needs. You may remove it only in labs, using `kubectl taint nodes --all node-role.kubernetes.io/control-plane-`. Decide your control-plane count now, and keep it odd.

### 6.7 Replacing a lost control-plane node

Section 6.6 gives the outline. Here is the order in more detail for a stacked three-node cluster where cp2 has failed for good.

First, confirm that cp1 and cp3 are healthy. Two of three members is a quorum, so the cluster still works. Check the etcd member list from cp1. Delete the dead Node object with `kubectl delete node cp2`. Then find the dead member's ID in the member list and remove it with `etcdctl member remove <cp2-member-id>`. Older releases may also keep an entry for the dead member in the `kubeadm-config` ConfigMap, and you should clean that up if it is present.

Then provision a fresh replacement host with the same preparation as the others. Run `kubeadm init phase upload-certs --upload-certs` on cp1 to get a new certificate key, and join the new node with `kubeadm join ... --control-plane --certificate-key <key>`. Check the member list again, and confirm three started members.

The order between deleting the Node object and removing the etcd member is a choice, and both orders appear in practice. The rule that does not change is that you never let the cluster drop below quorum while you work. Never add a new member while the old dead one still counts in the vote.

### 6.8 Removing a control-plane node in the lab

In a lab you can practise the whole cycle. Shut down the node, watch the VIP move, remove the member, delete the Node object, and join a new node. Keep the timings. They tell you how long a real incident would take.

### How it fails

1. The VIP does not move after the owner node is powered off. The other nodes do not win the leader election, or the ARP answer is not refreshed. Check the kube-vip pod logs on each control-plane node, and check `kubectl get lease -n kube-system`.
2. Two nodes answer for the same VIP. The clients see flapping, and the API alternates between two machines. Check `ip -br addr show` on each control-plane node, and look for the VIP on two interfaces.
3. A new control-plane join fails with a missing certificate key. The upload-certs Secret expired after two hours. Run `kubeadm init phase upload-certs --upload-certs` again.
4. Only two of three etcd members remain, and `kubectl` times out. Quorum is lost. Stop changing the cluster. Restore quorum first, using the restore steps in the operations chapter.
5. A control-plane node joins with the VIP as its advertise address. The API server then announces an address that moves, and other nodes fail in strange ways. Set `--apiserver-advertise-address` to the node's own address.

## 7. Load balancers on bare metal

### Basics before you start

In simple words, a load balancer takes one address and spreads traffic across several machines. A Service of type LoadBalancer asks the cloud for one. On bare metal, no cloud is there to answer the request, so the Service waits.

Two terms matter here. An ingress controller is a program that reads Ingress objects and routes web traffic by host name and path. An external IP is the address that outside clients use to reach a Service.

A tiny example. You create a Service of type LoadBalancer for a web app. On a cloud, the cloud gives it an external IP in a minute. On bare metal, the Service shows `<pending>` in the EXTERNAL-IP column for ever. Something inside the cluster must hand out that address, and MetalLB is the usual tool for that job.

### 7.1 Why the Service stays pending

A Service of type LoadBalancer has two parts. Kubernetes creates the Service and picks a cluster address. A controller outside the core asks an external system for an external IP. With no controller on bare metal, the second part never happens. The EXTERNAL-IP stays pending, and nothing in the event log says why, unless you know to look.

```bash
kubectl get svc -A
kubectl get svc web -n team-a -o wide
```

If you see `<pending>` under EXTERNAL-IP on a bare-metal cluster, the cause is almost always a missing load balancer tool, not a broken Service.

### 7.2 MetalLB in Layer 2 mode

MetalLB is an open source load balancer for bare metal. It has two modes. In Layer 2 mode, one node answers ARP for the external IP, and it sends traffic to the Service's pods. If that node fails, another node takes over. Layer 2 is simple, and it needs no router configuration. Its limit is that one node carries the traffic for each address at a time.

Install MetalLB first. The install method and the version change between releases, so check the current install guide. Then give it a pool of addresses and a mode. The example below uses the Layer 2 mode. The pool must not overlap DHCP, and it must not include the API VIP from Part 6.

```yaml
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata: { name: lab-pool, namespace: metallb-system }
spec:
  addresses:
    - 10.0.0.200-10.0.0.220
---
apiVersion: metallb.io/v1beta1
kind: L2Advertisement
metadata: { name: lab-l2, namespace: metallb-system }
spec:
  ipAddressPools: [lab-pool]
```

The IPAddressPool object names the addresses MetalLB may hand out. The L2Advertisement object tells MetalLB to answer for those addresses over ARP, using the pool above. Once the objects exist, a new Service of type LoadBalancer gets an address from the pool, and the EXTERNAL-IP column shows it.

Check it with `kubectl get svc` and `kubectl -n metallb-system get pods`. From another machine on the same network, `ping` or `curl` the address to confirm it answers.

### 7.3 MetalLB in BGP mode

In BGP mode, each node announces the external IPs to a router, using the Border Gateway Protocol. BGP is the protocol that routers use to share routes. This mode can spread traffic across several nodes at once, and it does not depend on one node answering ARP. The cost is that the router must be configured to accept the routes, so the network team must be involved.

The example below shows the shape of the objects. The AS numbers and the router address must match your network, so do not copy the values.

```yaml
apiVersion: metallb.io/v1beta2
kind: BGPPeer
metadata: { name: tor-1, namespace: metallb-system }
spec:
  myASN: 64512
  peerASN: 64513
  peerAddress: 10.0.0.1
---
apiVersion: metallb.io/v1beta1
kind: BGPAdvertisement
metadata: { name: lab-bgp, namespace: metallb-system }
spec:
  ipAddressPools: [lab-pool]
```

The BGPPeer object names the router and the two AS numbers. An AS number identifies a network in BGP. The BGPAdvertisement object says which pool to announce. Check the routes on the router, because a working MetalLB with a router that rejects the route still shows the Service as healthy on the cluster side.

### 7.4 Choosing L2 or BGP

Choose Layer 2 when the cluster sits on one flat network, your team cannot change the router, and one node per address is enough. Choose BGP when the network team can peer with the nodes, and you need traffic spread across several nodes or fast failover across racks. Both modes give the Service the same external IP, so the choice does not change the application.

### 7.5 Ingress controller behind the load balancer

An ingress controller is the program that reads Ingress objects and routes web traffic by host name and path. On bare metal, the usual pattern is an ingress controller Service of type LoadBalancer. MetalLB gives that Service one external IP. All web traffic for many apps enters through that one address. The controller then sends each request to the right app.

One ingress address serves most incoming requests. Adding a load balancer per workload adds little value and more addresses to manage. Put the ingress controller on a dedicated pool of nodes if its traffic is heavy, so application pods do not compete with it for CPU and network.

Check the path end to end. Confirm that the Service has an address, that the ingress pods run, and that a request sent to the address with the right host header reaches the app.

### 7.6 Other options

kube-vip can also provide Service load balancing, not only the API VIP. Cilium can announce load balancer addresses over BGP or ARP. These options change which component owns the address. The question you answer is the same: which address goes to which node, and how does a failed node give up its address.

### How it fails

1. A Service of type LoadBalancer stays pending on a bare-metal cluster. No load balancer tool is installed, or its pool has no free addresses. Check the MetalLB pods and the pool, then look for an exhausted range.
2. The address is assigned, but nothing answers. In Layer 2 mode, the ARP reply is blocked, or the pool overlaps another host. Check `ip neigh` on a client, and check the pool against the network.
3. The pool overlaps the API VIP or DHCP. Two machines claim the same address, and traffic flaps. Keep the pool clear of the VIP and of the DHCP range.
4. In BGP mode, the Service has an address, but the router does not show the route. The peer settings do not match on one side. Check the AS numbers and the peer address on both ends.
5. Ingress works from inside the cluster, and fails from outside. The external IP is on the wrong network, or a firewall blocks the port. Check the Service's EXTERNAL-IP and test it from outside the cluster.

## 8. Storage on bare metal

### Basics before you start

In simple words, storage is where data lives after a pod restarts. Pods are temporary, so anything they write to their own filesystem can vanish. A volume is a directory that outlives the pod. A PersistentVolume (PV) is a piece of real storage in the cluster. A PersistentVolumeClaim (PVC) is a request from a pod for storage of a given size. A StorageClass is a recipe that says how to create storage on demand.

A tiny example. A training job asks for a 500 GiB PVC. A StorageClass creates the matching PV on a storage system, and the pod mounts it. When the job ends, the PV can be kept or deleted, depending on the reclaim policy.

The storage chapter of this round covers the internals of volumes, PVs and CSI. This part covers the choices you make when the cloud does not make them for you.

### 8.1 Local persistent volumes

A local PV uses a disk that sits on one node. The disk is fast, and it costs little to set up. The catch is that the data lives on that node. If the node dies, the pod that uses the volume cannot run anywhere else until the node returns or the data is restored. Local PVs suit caches, scratch space and data that you can rebuild, such as training checkpoints you copy off-node.

A static local PV is one you create by hand, with a node affinity that pins it to one machine. Node affinity is a rule that says which node a volume may be used on. Dynamic local volumes are created on demand by a local provisioner, which is a controller that carves the volume from a local disk.

### 8.2 local-path for labs

The local-path provisioner is a simple dynamic option for labs. It creates a directory on the node's disk for each claim. It is easy to install, and it gives pods a working PVC in minutes. It has no replication, no snapshots and no capacity control. Use it in labs, not for data you cannot lose.

### 8.3 Rook-Ceph for distributed block and file storage

Ceph is a distributed storage system. It spreads data across several disks and machines, and it copes with the loss of a disk or a node. Rook is a Kubernetes operator that installs and manages Ceph for you. Rook-Ceph gives you block storage for databases and file storage that several pods can share.

The trade-off is size and effort. Ceph needs several nodes with spare disks, a fast network, and people who know how to run it. A small cluster with one spare disk per node is not a good fit. The operator is the easy part. Keeping the storage healthy over years is the hard part. Check the current Rook documentation for the minimum node and disk requirements before you plan a build.

### 8.4 NFS CSI for shared files

NFS is a network file system. A server exports a directory, and clients mount it over the network. The NFS CSI driver is a CSI plug-in that lets Kubernetes create and mount NFS volumes for pods. It gives you shared storage that many pods can read and write, which is useful for datasets and shared configuration.

The trade-off is speed and failure behaviour. NFS is slower than local disks, and the NFS server is a single point of failure unless you build it with its own redundancy. A stuck NFS mount can hang the pods that use it, so check the server before you blame the pod.

### 8.5 Other options

Topolvm and OpenEBS LocalPV are CSI drivers for local NVMe disks. Lustre, WEKA and VAST are parallel or high-performance file systems that AI sites use for large training datasets. Ceph-CSI connects Kubernetes to an existing Ceph cluster. Each one has its own operations model, so pick the one your team can run.

### 8.6 Compare the options

| Option | Data location | Shared across nodes | Survives a node loss | Effort to run | Good for |
|---|---|---|---|---|---|
| Local PV | One node's disk | No | No, unless rebuilt | Low | Caches, scratch, rebuildable data |
| local-path | One node's disk | No | No | Very low | Labs |
| Rook-Ceph | Spread across nodes | Yes, for block and file | Yes, with enough nodes | High | Databases and shared data at scale |
| NFS CSI | NFS server | Yes | Only if the server is redundant | Medium | Shared datasets and configuration |
| Topolvm or OpenEBS LocalPV | One node's NVMe | No | No | Medium | Fast local scratch for training |

### 8.7 Check storage on the cluster

The commands below show which storage classes exist, which volumes are bound, and which CSI drivers are installed.

```bash
kubectl get storageclass
kubectl get pv
kubectl get pvc -A
kubectl get csidrivers
kubectl get csinodes
```

If a PVC stays Pending, check the storage class name, then the provisioner pods, then the events on the claim. The storage chapter of this round covers the PVC and PV binding rules in full.

### How it fails

1. A PVC stays Pending on a cluster with no default storage class. The claim names no class, and no class is the default. Check `kubectl get storageclass` for the default annotation.
2. A pod with a local PV cannot start after its node died. The volume is pinned to that node. Restore the data to another node, or accept the loss if the data is rebuildable.
3. An NFS-backed pod hangs when the NFS server reboots. The mount is stuck, and the pod cannot finish a write. Check the server first, then the node's mount table.
4. A Rook-Ceph cluster is built on three nodes with one disk each, and it runs at reduced protection. The cluster works, but one more disk failure loses data. Plan the disks and nodes before you install.
5. A training job fills a local disk, and the node starts evicting pods. Check the disk usage on the node, and add a capacity limit to the job's writes.

## 9. Node OS, provisioning and lifecycle

### Basics before you start

In simple words, node lifecycle is the path a machine follows. It starts as a bare server, then it gets an operating system, joins the cluster, runs work, gets repaired or updated, and is finally removed. On a cloud, an autoscaler starts and deletes virtual machines for you. On bare metal, you must build that path yourself.

Three terms come up here. PXE, which stands for Preboot Execution Environment, is a way for a server to boot over the network. A BMC, or baseboard management controller, is a small computer inside a server that lets you power it on, off or reinstall it over the network. IPMI and Redfish are two standard ways to talk to a BMC.

A tiny example. A new GPU server arrives in a rack. Its BMC is plugged into the management network. Your provisioning tool tells the BMC to power the machine on and boot it from the network. The machine installs the OS image, and the bootstrap tool joins it to the cluster, all without a person at a keyboard.

The lifecycle steps for replacing and draining nodes are covered in the operations chapter of this round. This part covers the parts that happen before a node joins the cluster.

### 9.1 Immutable operating system images

An immutable image is an operating system that you do not change on the machine after it is built. You build the image once, test it, and then install that same image on every node. Upgrades mean building a new image and replacing nodes, not patching nodes in place. The benefit is that every node matches, and you can rebuild any node from scratch.

Talos Linux is an operating system built for Kubernetes. It has no shell and no SSH, and you manage it through an API. Flatcar Container Linux is a container-focused operating system that updates as a whole image. Both suit teams that want immutable nodes. Ubuntu and RHEL can also run immutable builds, if your team builds the images with a tool such as Packer.

### 9.2 Machine images versus configuration management

A machine has to come up with an operating system, certain packages and configuration. Something must determine the variable values, apply them and start the Kubernetes components. Two broad strategies are common: configuration management tools and machine images.

Configuration management tools such as Ansible, Chef, Puppet and Salt became popular when software was installed on virtual machines and run directly on the host. You describe how a machine must look, and the tool applies that description. These tools keep machines consistent well, and their playbooks live in version control.

They fall short for Kubernetes in the speed and reliability of bringing nodes online. If joining a new worker runs package installs that pull files over the network, the join takes much longer. Configuration can also fail. A package repository that is down, or a missing variable, can stop a node from joining. On an autoscaled cluster, that can prolong an availability problem. An autoscaler adds a node during a traffic spike, and if the node spends ten minutes installing packages, the spike is over before the node can help.

Machine images are the better choice for nodes. Install every required package into the image ahead of time, and the software is ready to run as soon as the machine boots. No package install depends on the network or on a repository being up. Machine images make the join more reliable and shorten the time before a node accepts traffic.

You can still use the tools your team knows to build the images. For example, with Packer you can use Ansible to build an image that is ready to apply whenever you need a node. An error in the playbook that builds the image is a small setback, because you see it at build time. The same error during a worker's join could cause an incident. Keep the build files in version control. When patches arrive, update the files, commit them, and let a pipeline build the image.

### 9.3 Provisioning with PXE

PXE boots a machine over the network. The machine asks a DHCP server for an address and a boot file. The boot file loads an installer or an image over the network, and the installer writes the OS to disk. DHCP is the service that hands out network addresses. A PXE server needs DHCP, TFTP or HTTP for the boot file, and the image itself.

Several tools run that process. Matchbox, MAAS, Tinkerbell and NVIDIA Base Command Manager (BCM) each handle the PXE side, and they differ in how much they manage. Some also control the BMC, so the tool can power a machine on, set its boot order and reinstall it. Pick the one that fits your team and your fleet size. Document the chosen tool in the same Git repository as the cluster config.

### 9.4 Cluster API with Metal3

Once you run many clusters, you need a way to create, upgrade and repair them the same way each time. Cluster API (CAPI) does this by modelling clusters as Kubernetes objects. The main objects are Cluster, KubeadmControlPlane for control-plane nodes, which supports rolling upgrades, and MachineDeployment, MachineSet and Machine for the workers. Each infrastructure provider has its own templates. For bare metal, the Metal3 provider uses Ironic and the BMC to provision machines, and it uses BareMetalHost objects to describe each server.

A MachineHealthCheck is a rule that finds an unhealthy node and asks CAPI to replace it. For GPU bare metal, CAPI with Metal3, Tinkerbell or MAAS automates provisioning from start to finish. Ansible and image pipelines still define what sits on each node.

The benefits are a uniform lifecycle, rolling image upgrades and health-based repair. The costs are that you must run the management cluster yourself, and GPU-specific readiness checks are not built in. You add those through hooks or operators.

Cluster API has a subtle failure mode in one layout. The autoscaler runs inside the workload cluster, but the Cluster and MachineDeployment objects live only in an external management cluster. The workload cluster then depends on the management cluster just to scale out during peak load. Running the Cluster API controllers and the workload cluster's own resources inside the workload cluster removes that runtime dependency.

### 9.5 Automation and reproducibility

Building a cluster by hand is a good way to learn, and a poor way to repeat the work. The second time you do it, you will forget a sysctl. The tenth time, you will type a version wrong. Automation turns each step into code that runs the same way every time. For repeatable clusters, work through these six steps.

1. Bake the preparation steps into an Ansible role or a machine image.
2. Keep your kubeadm config files in Git.
3. Use Terraform or a bare-metal provisioner to create the machines, and output an inventory.
4. Consider Kubespray or Cluster API.
5. Pin versions, and mirror packages and images.
6. Write a validation playbook that checks each node before it takes work.

The sketch below shows what the node preparation looks like as Ansible tasks. Each task is idempotent, which means running it twice leaves the node in the same state as running it once. That property matters, because you will run the playbook again when a node drifts.

```yaml
# sketch: Ansible tasks for node prep
- name: Kernel modules
  community.general.modprobe: { name: "{{ item }}", state: present, persistent: present }
  loop: [overlay, br_netfilter]
- name: Sysctls
  ansible.posix.sysctl: { name: "{{ item.k }}", value: "{{ item.v }}", sysctl_file: /etc/sysctl.d/99-k8s.conf, reload: true }
  loop:
    - { k: net.bridge.bridge-nf-call-iptables, v: 1 }
    - { k: net.ipv4.ip_forward, v: 1 }
- name: Disable swap
  ansible.builtin.command: swapoff -a
  when: ansible_swaptotal_mb > 0
- ansible.posix.mount: { name: swap, fstype: swap, state: absent }
```

### 9.6 Cordon, drain and replace

The operations chapter of this round covers cordon, drain, uncordon and node replacement in full. The short version is this. Cordon marks a node so no new pods land on it. Drain moves the existing pods off it, and it respects disruption budgets. Replace means you build a new node from the image and retire the old one. Do the drain before you power the old machine off, so that no pod is cut off in the middle of a write.

### How it fails

1. A new worker takes ten minutes to join, because it installs packages at join time. The autoscaler gives up before the node is ready. Move the packages into the machine image.
2. A PXE install boots the wrong image, because the boot order points at the disk. Check the BMC boot setting, and check the DHCP options that point at the boot file.
3. Two nodes built from one image have the same machine ID. The cluster sees one machine. Regenerate the machine ID on first boot, and check the identifiers in Part 3.
4. An image build passes, but a patch breaks the kubelet on every node that updates. Pin the versions in the image, and test the new image on one node before the rest.
5. A Cluster API machine is replaced, but the Node object stays in the cluster as NotReady. The old Node was not removed. Delete the stale Node object after the machine is gone.

## 10. Air-gapped installs, time and DNS

### Basics before you start

In simple words, an air-gapped install is one with no route to the internet. The nodes cannot pull images or packages from public sites, so you must bring those files to the cluster yourself. A private registry is a server inside your network that stores container images. A mirror is a copy of a public source that you keep inside your network.

A tiny example. You need the control-plane images for version 1.30.4. On a machine with internet access, you pull them and push them to your private registry. The cluster pulls from the private registry, and it never talks to the public internet.

Time and DNS are the two services that every node depends on. Time keeps certificates and etcd healthy. DNS lets the nodes and pods find each other by name. Both fail quietly at first, and they cause odd errors that look like something else.

### 10.1 Private registry and mirrors

Run a private registry that all nodes can reach. Copy every image the cluster needs into it: the control-plane images, the pause image, the CNI images, the CoreDNS image, the ingress images and your application images. Point each node's container runtime at the registry, so pulls go there.

Check what kubeadm needs before you start. The `kubeadm config images list` command prints the image names for a version. The `kubeadm config images pull` command pulls them, and the `--image-repository` flag sets the registry to pull from. Use the same flag on `kubeadm init`, so that the control plane uses your mirror.

```bash
kubeadm config images list --kubernetes-version v1.30.4
kubeadm config images pull --kubernetes-version v1.30.4 --image-repository registry.internal.example/k8s
sudo kubeadm init --config kubeadm-config.yaml --image-repository registry.internal.example/k8s
```

Replace the registry name with your own. The example name is not a real registry. The image repository flag changes the name for the core images. Check that the CNI, MetalLB and add-on manifests also point at your registry, because they do not follow the kubeadm flag. Each manifest needs its own image edit or a Helm value.

The sandbox image in the containerd config must point at the mirror as well. Without that, the first pod on each node fails to start, because the runtime cannot pull the pause image.

### 10.2 Package mirrors

Nodes also need operating system packages and the Kubernetes packages. Mirror the distribution's package repository inside your network, and mirror the Kubernetes package repository too. Point each node's package manager at the mirror. Pin the Kubernetes version in the mirror, so a node cannot install a version you have not tested.

The same idea applies to Helm charts and manifests. Keep copies in Git, or in an internal chart repository, and apply them from there. A cluster in an air gap depends on the artifacts you brought in. Track each artifact's version, its source and its checksum.

### 10.3 Time sync in depth

Part 3 installed chrony. Chrony keeps a node's clock close to a reference time server. In an air gap, you must provide that server inside your network. A GPS receiver or a radio clock can serve as the source. Otherwise, use a local server that your network team runs.

Check the clock with `chronyc tracking`. It shows the current offset and how fast the clock drifts. Check the sources with `chronyc sources`. A source marked with a star is the one in use. If no source is marked, the node has no reliable time, and certificates may start failing.

```bash
chronyc tracking
chronyc sources -v
timedatectl status
```

The `timedatectl status` command shows whether the system clock is synced. Set time sync before you build the cluster, not after. Certificate errors that look like a broken API often come from a clock that is minutes off.

### 10.4 DNS on the nodes and in the cluster

There are two DNS layers. The node DNS is what the operating system uses to resolve names. The cluster DNS is CoreDNS, which answers names for pods and Services. CoreDNS forwards other names to the node's resolver, so a wrong node resolver breaks names outside the cluster.

On Ubuntu and some other distributions, the node resolver is systemd-resolved. It listens on a local stub address, 127.0.0.53. A pod that copies that file can loop back to itself, because the address means something different inside a pod. CoreDNS then detects a forwarding loop and crashes. The fix is to point the kubelet at the file that lists the real upstream servers. The `resolvConf` setting in the kubelet configuration does that. The file is usually `/run/systemd/resolve/resolv.conf` on systemd-resolved hosts.

```bash
cat /etc/resolv.conf
ls -l /etc/resolv.conf
kubectl -n kube-system logs deploy/coredns
kubectl run -it --rm dns --image=busybox:1.36 --restart=Never -- nslookup kubernetes.default
```

The first two commands show the node resolver. The third shows CoreDNS logs, and a loop message there points at the stub address. The last command tests cluster DNS from a pod. Run it after any change to the node resolver.

### How it fails

1. The first pod on a node fails with an image pull error for the pause image. The sandbox image still points at a public registry. Update the sandbox image in the containerd config.
2. kubeadm init fails on image pulls, but the mirror has the images. The mirror has the wrong tags, or the repository path differs from the one kubeadm expects. Compare the list from `kubeadm config images list` with the mirror.
3. Certificate errors say a certificate is not yet valid. One node's clock is behind. Check `chronyc tracking` on that node.
4. CoreDNS crash-loops with a loop message. The kubelet copied the stub resolver file. Point `resolvConf` at the upstream file.
5. Pods resolve cluster names but not external names. The node resolver cannot reach the upstream servers, or a firewall blocks DNS. Test the upstream server from the node with the tools in the troubleshooting guide.

## 11. Bare-metal GPU nodes

### Basics before you start

In simple words, a GPU node is a worker that has one or more graphics processors, which are used for machine learning. Kubernetes does not know how to use a GPU by itself. A driver on the host must see the GPU, a runtime hook must pass it into the container, and a device plugin must tell the scheduler how many GPUs the node has.

Three terms come up here. The NVIDIA driver is the software on the host that talks to the GPU. The NVIDIA Container Toolkit is the piece that lets containerd hand the GPU to a container. A device plugin is a small program that reports a hardware resource to the kubelet, so pods can ask for it by name.

A tiny example. A pod asks for `nvidia.com/gpu: 1` in its resource limits. The scheduler finds a node that reports one allocatable GPU. The device plugin gives the container access to one GPU device file, and the container runs `nvidia-smi` and prints the GPU table.

### 11.1 Order of work

A GPU worker is a normal worker with extra software for the accelerator. The node first has to be a healthy worker, and only then can it expose its GPUs to the scheduler. Work in order. Each step assumes the step before it works, and a failure at step one makes every later step look broken.

Prepare the node the same way as any worker, then add the GPU stack. The steps run in this order.

1. Install the NVIDIA driver on the host, and verify it with `nvidia-smi`. The GPU driver part of this round covers the driver in detail.
2. Install the NVIDIA Container Toolkit. Configure containerd with `nvidia-ctk runtime configure --runtime=containerd`, then restart it. The toolkit lets containerd hand the GPU devices to a container that asks for them.
3. Run `kubeadm join` to add the node as a worker.
4. Install the NVIDIA device plugin. You can use the GPU Operator with `driver.enabled=false` instead, when the driver is already on the host. The device plugin tells the kubelet that this node has GPUs to offer.

### 11.2 Device plugin with Helm and a smoke test

Run the device plugin with Helm. Then check that the node advertises a GPU, and run a smoke test pod that calls `nvidia-smi`. If the smoke pod prints the GPU table, the whole chain works, from the driver up to the scheduler.

```bash
helm repo add nvdp https://nvidia.github.io/k8s-device-plugin && helm repo update
helm upgrade -i nvdp nvdp/nvidia-device-plugin -n nvidia-device-plugin --create-namespace --version 0.16.2 \
  --set gfd.enabled=true
kubectl get nodes -o json | jq '.items[] | {name:.metadata.name, gpu:.status.allocatable["nvidia.com/gpu"]}'
cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: Pod
metadata: { name: gpu-smoke }
spec:
  restartPolicy: Never
  containers:
    - name: cuda
      image: nvcr.io/nvidia/cuda:12.4.1-base-ubuntu22.04
      command: ["nvidia-smi"]
      resources: { limits: { nvidia.com/gpu: 1 } }
EOF
kubectl logs gpu-smoke
```

The Helm line installs the device plugin. The `gfd.enabled=true` setting turns on GPU feature discovery, which adds labels that describe the GPU model. The `jq` line is the check that matters most. It prints the number of GPUs each node advertises as allocatable. If the GPU node shows an empty value, the scheduler cannot see the GPU, and no pod that requests one will land there.

The smoke pod asks for one GPU through its resource limit. Its `restartPolicy` is `Never`, so the pod runs once and stops, and its logs stay available for you to read. Check the image tag against the driver version on the node, because the CUDA image must be one the driver supports.

### 11.3 Taint the GPU node

Taint the GPU node with `kubectl taint node gpu1 nvidia.com/gpu=present:NoSchedule`. Then add a matching toleration to GPU workloads, so CPU-only pods stay off the node. A taint is a mark on a node that keeps pods away unless they tolerate it. A toleration is the matching permission on a pod.

Without the taint, a CPU web server could land on an expensive GPU node and sit there doing nothing useful. Run the GPU smoke test before you schedule any real work on gpu1.

### 11.4 GPU operator or device plugin alone

The NVIDIA GPU Operator is a bundle that installs the driver, the container toolkit, the device plugin and feature discovery as one set. It suits a fleet, because one chart installs the whole stack the same way everywhere. Set the driver option to false when the host already has a driver, because that is the common case on a bare-metal fleet.

The device plugin alone suits a small cluster where you manage the driver and the toolkit yourself. Either choice works, as long as the smoke test passes on every GPU node.

### 11.5 GPU node checks

Check the GPU node in the same order as the stack. The commands below cover the host, the runtime and the scheduler.

```bash
nvidia-smi
nvidia-ctk runtime configure --runtime=containerd --dry-run
kubectl describe node gpu1 | grep -A8 Allocatable
kubectl get pods -n nvidia-device-plugin -o wide
```

If `nvidia-smi` fails on the host, the stack is broken at the bottom, and nothing above it will work. If the runtime configuration does not show the NVIDIA runtime, the container cannot get the GPU. If the allocatable count is zero, the device plugin is missing or failing.

### How it fails

1. `nvidia-smi` fails on the host after a kernel update. The driver module does not match the new kernel. Reinstall the driver for that kernel, or rebuild the image.
2. A GPU pod starts, but the GPU is not visible inside the container. The container toolkit was not configured for containerd. Run the configure command and restart containerd.
3. The GPU node shows zero allocatable GPUs. The device plugin pod is Pending or crash-looping on that node. Check its events and logs.
4. CPU pods land on the GPU node and use its CPU and memory. The taint was never applied. Apply the taint, and check the tolerations on the GPU workloads.
5. The GPU pod gets a permission error on a device file. The pod runs as non-root, and the device file belongs to a group the pod does not have. Check the device group and mode on the node before you run the pod as root.

## 12. Alternatives to kubeadm for bare metal

### Basics before you start

In simple words, kubeadm is a tool that builds the cluster and then steps back. Other tools build more of the stack for you, and they hide more of the steps. Each one trades control for convenience. Pick the one your team can operate, not the one with the most features.

A tiny example. A team of four runs one cluster on a managed service. They want to move to bare metal for GPU networking. They pick kubeadm, because it teaches them every step. Later, when they run dozens of clusters, they move to Cluster API, because the repetition becomes the problem.

### Compare the tools

| Tool | Approach | When it fits |
|---|---|---|
| kubeadm | Minimal bootstrapper; you assemble everything else | Learning, custom builds, clear control; basis for others |
| Kubespray | Ansible-driven, kubeadm-based installer with HA, CNI choices and add-ons | Bare-metal fleets with Ansible skills |
| RKE2 and K3s (Rancher) | Packaged distributions, simple installs, secure defaults | Edge and small clusters, quick HA, FIPS builds (RKE2) |
| Talos Linux | Immutable, API-managed OS for Kubernetes | Declarative node management, no SSH |
| OpenShift | Opinionated platform with operators, registry and authentication | Enterprise platforms |
| Cluster API (CAPI) | Clusters as Kubernetes objects, with providers such as Metal3, vSphere and cloud | Fleet automation |
| NVIDIA Base Command Manager (BCM) and DeepOps | Cluster management with Kubernetes and Slurm for DGX and HGX systems | NVIDIA reference environments |
| Managed services | GKE, EKS, AKS and GPU clouds | When you do not want to run the control plane |

FIPS is a US federal standard for cryptographic modules. A FIPS build uses cryptography validated to that standard. Slurm is a job scheduler that many HPC and AI sites use alongside or instead of Kubernetes.

Read the "when" column first. Ask what your team is willing to operate. A small team with no Ansible habit will struggle with Kubespray. A fleet of identical DGX boxes may suit BCM well.

### How to choose

Start with the question of who will answer the pager. A tool that your team cannot debug at night is the wrong tool, even if it has more features. Then ask how many clusters you will run. One cluster can be built by hand. Twenty clusters need repeatable automation, and Cluster API or a pipeline becomes worth the effort.

### How it fails

1. A team picks a distribution, then needs a setting that the distribution does not expose. They end up patching around the tool. Check the distribution's supported settings before you choose it.
2. A team picks kubeadm for twenty clusters, and each build differs slightly. Pick automation, and keep the cluster definitions in Git.
3. A team picks an installer that nobody on the team has used. The first outage takes hours, because nobody knows the tool's logs. Run a rehearsal build before the production one.

## 13. Bring-up troubleshooting guide

### Basics before you start

In simple words, bring-up is the first few hours of a new cluster, before it runs real work. Troubleshooting bring-up means finding out which layer is broken, and fixing that layer first. The layers, from bottom to top, are the clock, the kubelet, the container runtime, the network plugin, DNS and then Services.

A tiny example. A node is NotReady. The clock is fine, the kubelet runs, and the runtime starts containers. The network plugin is missing, so the node is not ready. Fixing the CoreDNS pods first would waste time, because they are waiting on the network.

Read each symptom below as a starting point. Most rows point at one layer. A failure at a lower layer makes every upper layer look broken too.

### 13.1 Symptoms and first checks

| Symptom | Likely cause | Commands |
|---|---|---|
| `kubeadm init` hangs at "waiting for the kubelet to boot up the control plane" | Kubelet crash-looping: swap on, cgroup driver mismatch, runtime not running, wrong CRI socket, images not pulled | `journalctl -u kubelet -f`, `crictl ps -a`, `systemctl status containerd`, `swapon --show` |
| Control-plane pods in CrashLoopBackOff | Wrong `advertiseAddress`, port in use, etcd data directory left from a previous install | `crictl logs`, then `kubeadm reset` and remove `/var/lib/etcd`, then init again |
| Node NotReady, with `network plugin is not ready: cni config uninitialized` | CNI not installed or failing | `ls /etc/cni/net.d`, CNI pod logs, pod CIDR mismatch |
| Worker join fails: "couldn't validate the identity of the API server" | CA hash wrong, token expired, endpoint unreachable or DNS fails | Recreate the token, check `curl -k https://k8s-api.lab.local:6443/healthz`, check the firewall |
| `x509: certificate is valid for ..., not <name>` | The API certificate SANs do not include the address you use | Regenerate the certificate with the right `certSANs`, or use a name it lists |
| `kubectl logs` or `exec` fail with TLS errors | Kubelet serving CSRs not approved (serverTLSBootstrap) | `kubectl get csr`, then approve the pending requests |
| CoreDNS Pending or CrashLoop | No CNI yet, or `/etc/resolv.conf` loops through 127.0.0.53 | `kubectl -n kube-system logs deploy/coredns`, set the kubelet `resolvConf` to the systemd-resolved upstream file |
| Pods cannot reach Services | `br_netfilter` or the bridge sysctl missing, kube-proxy mode, CNI policy | `sysctl net.bridge.bridge-nf-call-iptables`, `iptables-save \| grep KUBE-SVC`, kube-proxy logs |
| Pod-to-pod across nodes fails | Overlay port blocked, MTU mismatch, wrong pod CIDR | `tcpdump`, `ping -M do -s` with a size, CNI status |
| Time skew errors, or a certificate "not yet valid" | NTP broken | `chronyc tracking` |
| Control-plane join fails: "certificate key not found" | The upload-certs Secret expired after two hours | `kubeadm init phase upload-certs --upload-certs` |
| `etcdserver: request timed out` | Slow disk, CPU starvation or network | etcd metrics, `iostat`, move etcd to faster disks |
| Stuck node after `kubeadm reset` | Leftover CNI config, iptables rules, etcd data, kubelet state | The reset sequence in section 13.8 |

The most common causes are the kubelet, the CNI, DNS, certificates, time and etcd. Read the table as a set of starting points. You will often need one more check to be sure.

### 13.2 Kubelet not starting, and the cgroup driver

A kubelet that will not start usually leaves a clear message in its journal. Read the journal with `journalctl -u kubelet -n 100 --no-pager` before you change anything. The most common causes are swap on, a missing kernel module, a wrong runtime socket and a cgroup driver mismatch.

A cgroup driver mismatch means the kubelet and containerd use different drivers for resource limits. The kubelet refuses to start, and the message says the kubelet cgroup driver is different from the runtime cgroup driver. The exact wording changes between versions, so search the message text, not the words in this chapter. The fix is to set the same driver in both places. Use `systemd` in the kubelet configuration and `SystemdCgroup = true` in the containerd configuration, then restart containerd and the kubelet.

```bash
journalctl -u kubelet -n 100 --no-pager
grep SystemdCgroup /etc/containerd/config.toml
sudo systemctl restart containerd && sudo systemctl restart kubelet
```

### 13.3 Node NotReady with no CNI

When a node is NotReady and the kubelet log says the CNI config is uninitialized, the network plugin is missing or has not started. Check `/etc/cni/net.d` on the node. If the directory is empty, the plugin's pod has not written its config yet, or it never ran there. Check the CNI pods on that node. If they are crash-looping, read their logs. A pod CIDR mismatch between the CNI and the kubeadm config also keeps nodes NotReady.

### 13.4 CoreDNS Pending

CoreDNS stays Pending when no node can run it. On a fresh cluster, the usual reason is that the nodes are NotReady, which hides the pods behind a taint. Fix the node first, and CoreDNS will schedule. If CoreDNS runs but crash-loops, read its logs. A loop message points at the resolver, as covered in Part 10.

### 13.5 Certificates

Certificate problems show up as x509 errors. Read the error for three facts. Which name the client used, which names the certificate lists, and which time the certificate has. A client that uses a name the certificate does not list needs either a new certificate with that name or a change to the client's address. A certificate that is not yet valid points at a clock problem. A certificate that has expired points at renewal. Check the dates with `sudo kubeadm certs check-expiration`. The renewal steps are in the operations chapter of this round.

### 13.6 API VIP flapping

A VIP that flaps moves between control-plane nodes again and again. Clients see the API drop and return. The usual causes are two nodes claiming the same address, an interface name that differs from the one in the manifest, an API server that fails its health check, or slow etcd. Check the interface on each control-plane node with `ip -br addr show`. Look for the VIP on more than one node. Check the kube-vip or HAProxy pod logs, and the lease objects in `kube-system`.

```bash
ip -br addr show
ip neigh | grep 10.0.0.100
kubectl -n kube-system get lease
```

### 13.7 Other symptoms

When a node joins, but its Pods fail to reach the API, check the VIP path from a pod. Console case 6 in this chapter covers that failure in full.

### 13.8 Reset a node

To start over on a node, run this reset sequence. It removes the cluster state on that machine and clears the network rules the cluster created. Each line removes one kind of leftover, so a clean node can take a fresh install.

```bash
sudo kubeadm reset -f
sudo rm -rf /etc/cni/net.d /var/lib/etcd /var/lib/kubelet/* $HOME/.kube
sudo iptables -F && sudo iptables -t nat -F && sudo iptables -t mangle -F && sudo iptables -X
sudo systemctl restart containerd
```

Run the reset only on a lab node, because it removes the cluster state on that machine. On a production node, the same command would remove a live member and its data. Reboot the node after the reset if you also changed the network interfaces.

### How it fails

The symptoms in section 13.1 are the failures. Work upward through the layers. Confirm that the clock is right, then that the kubelet runs, then that the runtime starts containers, then that the CNI gives pods addresses, and only then that DNS and Services work.

## Lab checklist

Start by running the self-checking Python lab, `code/part05/kubeadm_bootstrap_validator_lab.py`, on your own machine. You do not need a cluster for this step. It tests two things. The first is the node preflight and CIDR non-overlap validator, `validate_node_preflight_and_cidrs`. It checks `swapoff -a`, the `overlay` and `br_netfilter` kernel modules, the bridge and forwarding sysctls, systemd cgroup driver alignment, and whether `node_cidr`, `pod_subnet` and `service_subnet` stay non-overlapping and match the CNI pool. The second is the `kubeadm join` credential verifier, `verify_kubeadm_join_credentials`. It checks the `[a-z0-9]{6}.[a-z0-9]{16}` bootstrap token format, the `--discovery-token-ca-cert-hash` pinning, and the 2-hour `--upload-certs` key expiry.

```bash
python3 code/part05/kubeadm_bootstrap_validator_lab.py
```

Work through this checklist on your lab machines. Each step builds on the one before it, so do them in order. Check each output yourself before you move on.

1. Provision the machines and prepare them as in Part 3. Write down the version matrix and CIDRs, then verify prerequisites with a script.
2. Install containerd with `SystemdCgroup = true`, then verify it with `crictl info`.
3. Install kubeadm, kubelet and kubectl pinned to their versions, and write `kubeadm-config.yaml`. Then run `kubeadm init`. Inspect the `/etc/kubernetes` files, the certificates (`openssl x509 -in apiserver.crt -noout -text | grep -A1 'Subject Alternative'`) and the static pod manifests.
4. Install the CNI and watch the nodes become Ready. Join two workers, and approve CSRs if you use serving-certificate bootstrap.
5. Deploy an nginx Deployment, a Service and a NodePort. Test from outside, test DNS and cross-node pod networking, and run a netshoot debugging pod.
6. Practise the failure cases. Stop containerd on a worker, stop the kubelet, break the pod CIDR, use the wrong cgroup driver, expire a token and rejoin, and introduce time skew. Read the symptoms and fix each one.
7. Convert to HA. Add kube-vip or HAProxy, join cp2 and cp3, then kill cp1 and verify API continuity and leader election.
8. Take an etcd snapshot and test a restore on a spare machine. The operations chapter of this round covers the steps.
9. Add a GPU node, or simulate one with a fake extended resource through `kubectl patch node ... --subresource=status`. Install the device plugin and run the smoke pod.
10. Rebuild the whole cluster from your Ansible role and config in under an hour, and record the timings.
11. Tear the cluster down with `kubeadm reset`, and verify that nothing remains.

Keep the timings from step 10, since they are the measure of how fast your rebuild is. A rebuild that takes three hours is a warning sign, because it means your recovery plan depends on memory and luck.

## Common mistakes

Each mistake below can be avoided by reading the earlier parts of this chapter. Most of them come from skipping a step that looked optional on the day.

- Skipping the cgroup driver setting, swap-off or the kernel modules. That leads to kubelet crash loops.
- Forgetting the control-plane endpoint before the first init. That makes the HA conversion painful.
- A pod CIDR that overlaps the node or corporate network. A CNI pod CIDR that does not match the one kubeadm uses.
- Mixing Kubernetes versions beyond the skew policy. Leaving packages unheld, so they upgrade on their own.
- Joining nodes with expired tokens or the wrong CA hash, then "fixing" it with the unsafe skip-verification flag. That removes the protection the hash gives you.
- Leaving the control plane schedulable in production, or putting workloads on etcd nodes.
- Not approving kubelet serving CSRs, and then using insecure kubelet TLS flags everywhere.
- Treating a single control plane as production, with no etcd backups.
- Pulling images from the internet on every node with no mirror, which brings rate limits and outages.
- Installing packages at join time instead of baking them into the image.
- Giving a Service of type LoadBalancer no load balancer tool, and then assuming the cloud will fix it.
- Using a local disk for data that cannot be rebuilt.

Review your build against this list before you call the cluster production-ready. Then review it again after the first upgrade, because some of these mistakes only show up when the version changes.

## Interview angles

You may be asked to explain this chapter out loud, so practise the answers below. Say each answer in your own words first, then check it against the parts above.

- What does a managed Kubernetes service hide, and what do you own on bare metal?
- Walk me through bootstrapping a cluster with kubeadm. What do the phases do, and which files and certificates do they create?
- Why must swap be off, and what are the prerequisite sysctls and modules?
- How does a worker join securely, and what are the token and the CA hash for?
- How do you build an HA control plane with kubeadm? Why an odd number of etcd members?
- How do you choose between stacked and external etcd?
- A node is NotReady with "cni config uninitialized". What do you check?
- A Service of type LoadBalancer stays pending on bare metal. What is missing, and how do you add it?
- What is the difference between MetalLB Layer 2 mode and BGP mode?
- Which storage option would you pick for a shared dataset, and which for local scratch?
- How do you rotate certificates, and what expires after a year?
- kubeadm vs Kubespray vs managed Kubernetes for a GPU cluster: which would you choose?

## Exercises

Each exercise gives you one situation and one question to work out. Use the code and the cluster to check your answers, and write down what you observe.

1. Start with the network plan. Explain why the pod network, the Service network and the host network must never overlap. Then explain why the control-plane endpoint must be set before `kubeadm init`. Finally, explain why each step in Part 3 is required, including swap-off, the overlay and br_netfilter modules, the bridge sysctl, the forwarding sysctl, the systemd cgroup driver and the version hold.
2. Trace the phases of `kubeadm init`, from preflight to addon. List the files each phase creates in the PKI directory, the manifests directory and the kubeconfig files in `/etc/kubernetes`.
3. Work through the CNI and secure worker TLS bootstrapping. Explain why cp1 stays NotReady until a CNI is installed. Explain why CoreDNS stays Pending for the same reason. Then explain how the token and the CA hash together stop a rogue API server from taking the token during `kubeadm join`. Finally, explain how serving-certificate bootstrap affects `kubectl logs` and `exec`.
4. Build the highly available control plane with kube-vip or HAProxy, `--control-plane` and `--upload-certs`. Trace how the VIP moves between control-plane nodes. Explain how the upload-certs Secret is used by the join command. Then verify the three-member etcd cluster, and watch the leader failover when cp1 is powered off.
5. Add the GPU worker. Trace the four steps in Part 11 to join gpu1. Then write the commands for contexts and for last-applied inspection from Part 5.
6. Compare the deployment models. Set managed Kubernetes, prebuilt installers and kubeadm with custom automation against each other. Compare them across control, toil and bare-metal requirements. Then diagnose three failures from the troubleshooting guide. The first is kubeadm init hanging while it waits for the kubelet. The second is CoreDNS crash-looping on a resolver loop. The third is dirty state left after a reset.

Pick the exercise that covers the part you understand least, and start there. Work through it on your own lab machines, so you can check each answer against real output.

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: kubeadm init fails preflight

Situation: you run `sudo kubeadm init --config kubeadm-config.yaml` on a new machine. The command stops in the first phase and prints errors before it writes any files.

What you check first:

1. `swapon --show` to see whether swap is on.
2. `lsmod | grep -E 'overlay|br_netfilter'` to see whether the kernel modules are loaded.
3. `sysctl net.bridge.bridge-nf-call-iptables net.ipv4.ip_forward` to see the sysctl values.
4. `sudo ss -ltnp | grep -E ':6443|:10250|:2379'` to see whether a needed port is already in use.

What the output tells you: a line such as `[ERROR Swap]: running with swap on is not supported` names the problem. A line such as `[ERROR FileContent--proc-sys-net-bridge-bridge-nf-call-iptables]` means the bridge sysctl is missing, and the module is not loaded. A port in use names the process that holds it. The preflight phase checks these things before it changes anything, so a failed preflight leaves the machine clean.

The fix: turn swap off in both the running system and `/etc/fstab`, load the two kernel modules, apply the sysctls, and stop the process that holds the port. Then run init again. Do not skip the checks with an ignore flag, because each check stops a failure that shows up later as a harder problem.

#### Case 2: Node stuck NotReady (CNI missing)

Situation: cp1 finished init two hours ago and still shows NotReady. The API answers, and the control-plane pods run.

What you check first:

1. `kubectl get nodes -o wide` to confirm the node and its status.
2. `kubectl describe node cp1` and read the Conditions section, especially the Ready condition message.
3. `ls /etc/cni/net.d` on cp1 to see whether a CNI config file exists.
4. `kubectl get pods -A -o wide | grep -iE 'calico|cilium|flannel'` to see whether any CNI pods exist.

What the output tells you: a Ready condition message such as `cni plugin not initialized` or `cni config uninitialized` means the network plugin has not written its config. An empty `/etc/cni/net.d` and no CNI pods mean the plugin was never installed. CNI pods that exist but crash point at the plugin itself, so read their logs with `kubectl logs` on the pod.

The fix: install the CNI as described in Part 4, using the pod CIDR from the init file. Wait for the CNI pods to reach Running. The node turns Ready when the config file appears. Verify with a cross-node ping test.

#### Case 3: kubelet crash looping (cgroup driver mismatch)

Situation: a new worker, w2, shows NotReady. On the node, the kubelet restarts every few seconds.

What you check first:

1. `systemctl status kubelet` to see the restart count and the last exit.
2. `journalctl -u kubelet -n 100 --no-pager` and read the last error lines.
3. `grep SystemdCgroup /etc/containerd/config.toml` to see the runtime setting.
4. `grep cgroupDriver /var/lib/kubelet/config.yaml` to see the kubelet setting.

What the output tells you: a journal line that says the kubelet cgroup driver is different from the runtime cgroup driver names the mismatch. If the containerd line shows `SystemdCgroup = false`, the runtime is on the default driver. If the kubelet file says `cgroupfs` and containerd says systemd, the two disagree in the other direction. The wording of the message varies by version, so search for the key words, not the exact text.

The fix: set both sides to systemd. Change `SystemdCgroup` to true in the containerd config, restart containerd, then restart the kubelet. The kubelet should stop restarting. Check the node with `kubectl get nodes` after a minute, because the node needs a few seconds to report.

#### Case 4: Service LoadBalancer pending

Situation: a team deploys a web app with a Service of type LoadBalancer in namespace team-a. The EXTERNAL-IP column shows pending for ten minutes.

What you check first:

1. `kubectl get svc web -n team-a -o wide` to confirm the Service and its type.
2. `kubectl describe svc web -n team-a` and read the events.
3. `kubectl -n metallb-system get pods` to see whether MetalLB runs.
4. `kubectl get ipaddresspools,l2advertisements -n metallb-system` to see the pool and the mode.

What the output tells you: no MetalLB pods means no tool is installed to answer the request. MetalLB pods that run but no pool object means the pool was never created. A pool with no free addresses shows its allocation in the MetalLB logs, and the Service events may say the pool is exhausted. A Service that has an external IP but does not answer points at ARP or the network, not at the load balancer.

The fix: install MetalLB, create an IPAddressPool with a free range that does not overlap DHCP or the API VIP, and create an L2Advertisement for it. Then check the Service again. The EXTERNAL-IP should show an address from the pool within a short time. Test it from another machine on the same network.

#### Case 5: Control-plane node lost in an HA cluster (etcd member removal and re-join)

Situation: cp2 has failed for good. The hardware will not come back. `kubectl get nodes` shows cp2 as NotReady, and kubectl still answers from the VIP.

What you check first:

1. `kubectl get nodes` to confirm which node is down, and check that cp1 and cp3 are Ready.
2. `kubectl -n kube-system get pods -l component=etcd -o wide` to see which etcd pods run.
3. Run `etcdctl member list -w table` inside etcd-cp1 to see all members and their status.
4. `kubectl get lease -n kube-system` to confirm the scheduler and controller manager leaders moved to live nodes.

What the output tells you: the API still answers, and the member list shows three members with two started and healthy. Quorum is two of three, so the cluster can still change. If two members were lost, the API would time out, and that would be a quorum loss, not a single node failure. Stop and follow the restore steps in the operations chapter in that case.

The fix: delete the dead Node object with `kubectl delete node cp2`. Remove the dead member from etcd with `etcdctl member remove <cp2-member-id>`, using the member ID from the list. Check the member list again, and confirm two members remain. Provision a new host with the same preparation. On cp1, run `kubeadm init phase upload-certs --upload-certs`, then join the new host with `--control-plane` and the new certificate key. Check the member list, and confirm three started members.

#### Case 6: Pods cannot reach the API VIP

Situation: a controller pod on w1 logs connection timeouts to the Kubernetes API. The same request works from cp1. The other pods on w1 run fine.

What you check first:

1. From a pod on w1, run `kubectl run -it --rm api --image=curlimages/curl --restart=Never -- curl -sk https://10.96.0.1:443/version` to test the in-cluster API address.
2. `kubectl get endpointslices -n default` to see which control-plane addresses the Service sends traffic to.
3. From w1 itself, run `curl -k https://k8s-api.lab.local:6443/healthz` to test the VIP from the node.
4. `kubectl -n kube-system get pods -l k8s-app=kube-proxy -o wide` to confirm kube-proxy runs on w1.

What the output tells you: if the node can reach the VIP but the pod cannot, the problem is in the pod path, such as kube-proxy rules or the CNI. If the endpoint slices list addresses that are not reachable from w1, the control-plane address in the Service is wrong. If the node cannot reach the VIP at all, check the VIP first, using the steps in the HA part.

The fix: restart kube-proxy on the node if its rules are missing, and check the CNI pods on w1. If the VIP is the problem, check which control-plane node owns it and that the kube-vip pod runs. Verify the fix with the same pod test, and then with a request from a second node.

## Sources and review status

The chapter draws on two books. Kubernetes: Up and Running (third edition) covers cluster setup, the common kubectl commands, and bare-metal cluster assembly. Production Kubernetes covers path to production, deployment models, the bare-metal versus virtualized trade-offs, cluster sizing, add-on installation and machine image automation. The synthesis in this chapter, including the kubeadm, kube-vip and Ansible snippets, follows upstream kubeadm documentation and is the author's own build.

Status: the commands in this chapter are not verified on live hardware. The version numbers, address ranges, token and certificate lifetimes, and the CNI and MetalLB versions are examples. Check each one against the current release notes before you use it. The source notes report that the validator script in the lab checklist passed on the author's machine.

## Checkpoint questions (20)

<details>
<summary>1. Why must swap be disabled (`swapoff -a`), and why are the `overlay` and `br_netfilter` kernel modules plus `net.bridge.bridge-nf-call-iptables = 1` required on every node?</summary>

- **`swapoff -a`:** By default, `kubelet` refuses to start if swap is active. Kubernetes QoS classes (`Guaranteed`, `Burstable`) and memory eviction thresholds expect deterministic physical RAM accounting (`memory.max`). Swapping a latency-sensitive GPU training process to disk destroys gang-synchronous step times.
- **`overlay` module:** It provides the `overlayfs` union filesystem that `containerd` or `CRI-O` use for container root filesystems.
- **`br_netfilter`, `net.bridge.bridge-nf-call-iptables = 1` and `net.ipv4.ip_forward = 1`:** These make sure L2 bridged Pod traffic passes through the host's `netfilter` and `iptables` chains. That is required for `kube-proxy` `ClusterIP` Service DNAT and CNI `NetworkPolicy` enforcement. They also let the kernel route packets between Pod and host interfaces.
</details>

<details>
<summary>2. Why does `systemctl enable --now kubelet` crash-loop immediately after installing the `kubelet` package, before `kubeadm init` or `kubeadm join` is run?</summary>

This is completely normal and expected. The `kubelet` systemd unit needs `/var/lib/kubelet/config.yaml` and `/etc/kubernetes/kubelet.conf` (or `--bootstrap-kubeconfig`). Those files **do not exist until `kubeadm init` or `kubeadm join` generates them** during the `kubeconfig` and `kubelet-start` phases.
</details>

<details>
<summary>3. Why should you always set `controlPlaneEndpoint: "k8s-api.lab.local:6443"` and `apiServer.certSANs` in `ClusterConfiguration` even if you start with a single control-plane node?</summary>

`controlPlaneEndpoint` sets the canonical DNS name or VIP address. It is written into `kubeadm-config`, `cluster-info` and every node's `kubelet.conf`. Suppose you initialise `cp1` with its raw node IP (`10.0.0.11:6443`) and leave out `controlPlaneEndpoint`. Converting the cluster to a 3-node HA control plane later means regenerating the API server certificates (`certSANs`) by hand, editing ConfigMaps, and rewriting `/etc/kubernetes/kubelet.conf` on every worker node. If you point `controlPlaneEndpoint` at a DNS name or VIP (`10.0.0.100:6443`) from day 1, adding `cp2` and `cp3` becomes a single `kubeadm join --control-plane` command.
</details>

<details>
<summary>4. Walk through the 11 phases of `kubeadm init` and the directories they populate on `cp1`.</summary>

1. **`preflight`:** Checks root privileges, swap off, free ports (`6443`, `2379–2380`, `10250–10259`), kernel modules and CRI socket reachability.
2. **`certs`:** Generates the cluster CA, etcd CA, front-proxy CA, the ServiceAccount keypair (`sa.key`/`sa.pub`) and leaf TLS certificates in **`/etc/kubernetes/pki/`**.
3. **`kubeconfig`:** Generates `admin.conf`, `super-admin.conf`, `kubelet.conf`, `controller-manager.conf` and `scheduler.conf` in **`/etc/kubernetes/`**.
4. **`kubelet-start`:** Writes `/var/lib/kubelet/config.yaml` and starts `kubelet`.
5. **`control-plane`:** Writes static Pod manifests (`kube-apiserver.yaml`, `kube-controller-manager.yaml`, `kube-scheduler.yaml`) into **`/etc/kubernetes/manifests/`**.
6. **`etcd`:** Writes the static Pod manifest **`/etc/kubernetes/manifests/etcd.yaml`** (`dataDir: /var/lib/etcd`).
7. **`upload-config`:** Uploads `ClusterConfiguration` and `KubeletConfiguration` to `kube-system` ConfigMaps (`kubeadm-config`, `kubelet-config`).
8. **`upload-certs`:** When `--upload-certs` is passed, it encrypts control-plane PKI private keys into the `kube-system/kubeadm-certs` Secret, which has a **2-hour TTL**.
9. **`mark-control-plane`:** Applies the label `node-role.kubernetes.io/control-plane` and the taint `node-role.kubernetes.io/control-plane:NoSchedule`.
10. **`bootstrap-token`:** Creates a 24-hour bootstrap token Secret in `kube-system`, along with RBAC rules for node TLS bootstrapping.
11. **`addon`:** Deploys the **`coredns`** Deployment and Service and the **`kube-proxy`** DaemonSet.
</details>

<details>
<summary>5. What are the default lifetimes of the CA certificates and leaf certificates created by `kubeadm` in `/etc/kubernetes/pki`, and how do you check or renew them?</summary>

- **Root CAs (`ca.crt`, `etcd/ca.crt`, `front-proxy-ca.crt`):** Valid for **10 years**.
- **Leaf certificates (`apiserver.crt`, `apiserver-kubelet-client.crt`, `front-proxy-client.crt`, `etcd/server.crt`, `etcd/peer.crt`):** Valid for **1 year**, and renewed automatically during `kubeadm upgrade apply`.
- **Check expiration:** Run `sudo kubeadm certs check-expiration`.
- **Manual renewal:** Run `sudo kubeadm certs renew all`, then restart the control-plane static pods. You can do that with `crictl stopp`, or by moving the manifests out of `/etc/kubernetes/manifests/` and back in.
</details>

<details>
<summary>6. Why does `cp1` remain `NotReady` and `coredns` remain `Pending` right after `kubeadm init` finishes?</summary>

`kubeadm init` intentionally does **not** install a CNI plugin. Until a CNI plugin (Calico, Cilium or Flannel) writes its configuration into `/etc/cni/net.d/`, the kubelet's network readiness check fails with `network plugin is not ready: cni config uninitialized`. That keeps the node condition at `Ready=False`, with the `node.kubernetes.io/not-ready:NoSchedule` taint. The taint in turn stops the `coredns` Deployment pods from being scheduled. Once the CNI DaemonSet writes `/etc/cni/net.d/` and starts, `cp1` turns `Ready` and `coredns` moves to `Running`.
</details>

<details>
<summary>7. How do `--token` and `--discovery-token-ca-cert-hash` work together during `kubeadm join`?</summary>

When a new worker runs `kubeadm join k8s-api.lab.local:6443 --token <id>.<secret> --discovery-token-ca-cert-hash sha256:<hash>`, three things happen.

1. The worker fetches the public `cluster-info` ConfigMap. It contains the cluster's root `ca.crt`, and it is signed with a JWS signature made with the bootstrap `<secret>`.
2. The worker hashes the public key of `ca.crt` with SHA-256 and checks that it equals `--discovery-token-ca-cert-hash`. This is what prevents a Man-in-the-Middle attacker from spoofing the API server.
3. With the now-trusted `ca.crt` and the bootstrap token, which is valid for **24 hours** by default, the `kubelet` connects over TLS to `kube-apiserver`. It submits a **Certificate Signing Request (`CSR`)** for its own unique `system:node:<hostname>` client certificate. The `csrapproving` controller in `kube-controller-manager` signs it, and the kubelet writes **`/etc/kubernetes/kubelet.conf`**.
</details>

<details>
<summary>8. What does `serverTLSBootstrap: true` in `KubeletConfiguration` do, and what happens if you forget to approve the resulting CSRs?</summary>

By default, the `kubelet` generates a **self-signed** serving certificate for its HTTPS API on port `10250`. That means `kube-apiserver` or `metrics-server` cannot verify the kubelet's serving certificate cryptographically, unless you use `--kubelet-insecure-tls`. Setting **`serverTLSBootstrap: true`** tells each `kubelet` to submit a `CertificateSigningRequest` (`kubernetes.io/kubelet-serving`) that the cluster CA signs. Until you approve those CSRs, by running `kubectl get csr && kubectl certificate approve <csr-name>` or `kubelet-csr-approver`, **`kubectl logs`, `kubectl exec`, `kubectl port-forward` and `metrics-server` fail with TLS certificate verification errors**.
</details>

<details>
<summary>9. In *Kubernetes: Up and Running* Chapter 4, how do you create and switch `kubectl` contexts, and how do you inspect the `last-applied-configuration` annotation?</summary>

- **Create and switch contexts:** Run these two commands.

  ```bash
  kubectl config set-context my-context --namespace=mystuff
  kubectl config use-context my-context
  ```

- **Inspect or edit the client-side `kubectl.kubernetes.io/last-applied-configuration` annotation:** Use one of these three commands.
  - `kubectl apply -f myobj.yaml view-last-applied`
  - `kubectl apply -f myobj.yaml edit-last-applied`
  - `kubectl apply -f myobj.yaml set-last-applied`
</details>

<details>
<summary>10. In *Kubernetes: Up and Running* Chapter 4, what is the difference between `kubectl exec` and `kubectl attach`?</summary>

- **`kubectl exec -it <pod> -- /bin/sh`:** Starts a **brand-new process** inside the running container's namespaces and cgroups. It needs a shell or a binary such as `/bin/sh` in the container image, so it fails on `scratch` or `distroless` images.
- **`kubectl attach -it <pod>`:** Attaches your terminal to the `stdin`, `stdout` and `stderr` streams of the **already-running PID 1 main container process**. It does not start a new binary inside the container.
</details>

<details>
<summary>11. How does `kube-vip` provide a highly available control-plane endpoint on bare metal without an external hardware load balancer?</summary>

`kube-vip` runs as a **Static Pod** (`/etc/kubernetes/manifests/kube-vip.yaml`) next to `kube-apiserver` on all 3 control-plane nodes: `cp1`, `cp2` and `cp3`. It uses Kubernetes Lease leader election in ARP/L2 mode, or BGP peering in L3 mode, to pick one leader. The elected leader binds the virtual IP (`10.0.0.100` / `k8s-api.lab.local`) to its network interface, and it answers ARP requests. On failover it sends a gratuitous ARP. If `cp1` goes down, `cp2` or `cp3` wins the Lease within seconds and claims `10.0.0.100` seamlessly.
</details>

<details>
<summary>12. How does joining a second control-plane node (`cp2`) differ from joining a worker node (`w1`), and what happens if `--upload-certs` was run more than 2 hours ago?</summary>

Joining a control-plane node needs **`--control-plane --certificate-key <64-char-hex-key>`**, on top of `--token` and `--discovery-token-ca-cert-hash`. `kubeadm` uses the certificate key to download and decrypt the cluster CA private key (`ca.key`), the `etcd/ca.key` and the ServiceAccount key (`sa.key`) from the `kube-system/kubeadm-certs` Secret. That lets `cp2` mint its own local static pod certificates and join the stacked `etcd` Raft cluster. For security, `kubeadm` deletes the `kubeadm-certs` Secret automatically after **2 hours**. If it has expired, run **`sudo kubeadm init phase upload-certs --upload-certs`** on `cp1` to generate a fresh 2-hour key.
</details>

<details>
<summary>13. Why does `coredns` enter `CrashLoopBackOff` with `loop ... detected` on Ubuntu nodes running `systemd-resolved`, and how does `kubeadm` / `kubelet` handle it?</summary>

On Ubuntu hosts that run `systemd-resolved`, `/etc/resolv.conf` points to the local stub resolver, **`nameserver 127.0.0.53`**. When `coredns` pods inherit that file from the node to forward external DNS queries, `127.0.0.53` inside the pod's own network namespace points back at the `coredns` pod itself. That creates an endless forwarding loop, which CoreDNS's `loop` plugin catches. The fix is to set `resolvConf: /run/systemd/resolve/resolv.conf` in `KubeletConfiguration`. `kubeadm` detects this automatically when `systemd-resolved` is active at init time.
</details>

<details>
<summary>14. Why must every node in a Kubernetes cluster have a unique hostname, MAC address, and `/sys/class/dmi/id/product_uuid`?</summary>

The `kubelet` and cloud or network plugins use the hostname, the primary interface MAC address and the SMBIOS `product_uuid` to identify each `Node` object. They use these values to allocate per-node Pod CIDR blocks and to track volume attachments. Suppose two VMs are cloned from the same template without regenerating the MAC addresses, `product_uuid` and `/etc/machine-id` (or hostnames). The second node then overwrites the first node's registration in `kube-apiserver`. The result is erratic `Ready`/`NotReady` flapping and broken Pod routing.
</details>

<details>
<summary>15. Why must `apt-mark hold kubelet kubeadm kubectl` be run immediately after installing the Kubernetes packages?</summary>

Without `apt-mark hold`, an unattended `apt-get upgrade` or a security patching job can silently upgrade `kubelet` and `kubeadm` to the latest patch or minor version in the repository. That breaks Kubernetes's version skew policy, which says `kubelet` must never be newer than `kube-apiserver`. It can also restart `kubelet` outside a controlled maintenance drain.
</details>

<details>
<summary>16. What are the exact steps to add a bare-metal GPU worker node (`gpu1`) to a `kubeadm` cluster and protect it from CPU-only pods?</summary>

1. Prepare the OS prerequisites: disable swap, load `overlay` and `br_netfilter`, set the sysctls, install chrony, and configure `containerd` with `SystemdCgroup = true`.
2. Install the host **NVIDIA GPU driver** and confirm that `nvidia-smi` works. Install the **NVIDIA Container Toolkit**, then run `sudo nvidia-ctk runtime configure --runtime=containerd` and restart `containerd`.
3. Run `sudo kubeadm join ...` to join the cluster.
4. Taint the node with **`kubectl taint node gpu1 nvidia.com/gpu=present:NoSchedule`**.
5. Deploy the **NVIDIA Device Plugin**, or the GPU Operator with `driver.enabled=false`. Then verify that `status.allocatable["nvidia.com/gpu"]` reports the expected GPU count.
</details>

<details>
<summary>17. In *Production Kubernetes* Chapters 1 and 2, why is Kubernetes described as an "engine" or "foundation" rather than a finished PaaS like Heroku or Cloud Foundry?</summary>

Prebuilt PaaS offerings such as `Heroku` and `Cloud Foundry` give developers a "move-in-ready apartment" for 12-factor web apps. They break down once you need custom GPU scheduling, RDMA networking, DaemonSets or stateful distributed operators. Kubernetes instead gives you a modular **foundation**, with standardized plug-in interfaces (**CRI, CNI, CSI, CPI, Device Plugins, Webhooks, CRDs**). Platform engineers can then build a custom application or AI platform that fits their exact hardware and organizational needs.
</details>

<details>
<summary>18. In *Production Kubernetes* Chapter 2, what virtualization conveniences do you lose when running Kubernetes on bare metal, and what tools replace them?</summary>

On bare metal, you lose cloud and hypervisor APIs for instant VM cloning, virtual networks, cloud load balancers (`Service type=LoadBalancer`) and elastic block storage. You replace them with these tools.

- **PXE and image provisioning, with BMC control:** NVIDIA Base Command Manager (`BCM`), Canonical MAAS, Tinkerbell, Matchbox or Metal3 (`Cluster API Provider Metal3`), driving IPMI or Redfish.
- **OS and node consistency:** Immutable golden images built with **Packer + Ansible**, or Talos Linux or Flatcar.
- **Service load balancing:** **MetalLB**, **Cilium BGP or L2 announcements**, or **kube-vip**.
- **Storage:** Local NVMe CSI (`topolvm`, `openebs-localpv`), plus distributed or parallel filesystems (`Ceph-CSI`, `Lustre`, `WEKA`, `VAST`).
</details>

<details>
<summary>19. Why is running `sudo kubeadm reset -f` alone NOT sufficient to completely clean a node before re-initializing or switching CNI plugins?</summary>

`kubeadm reset -f` stops `kubelet`, removes the static Pod containers, and cleans `/etc/kubernetes` and `/var/lib/kubelet`. It does **not** delete `/etc/cni/net.d/*`, the CNI virtual interfaces (`cali*`, `cilium_*`, `flannel.1`, `cni0`), or the `iptables` and IPVS rules. Leftover `/etc/cni/net.d/10-calico.conflist` files or stale `KUBE-SVC-*` iptables chains will break the next install. So always follow `kubeadm reset -f` with `rm -rf /etc/cni/net.d /var/lib/etcd $HOME/.kube`, flush `iptables` and `ipvsadm`, and restart `containerd` or reboot the node.
</details>

<details>
<summary>20. How do you replace a permanently failed control-plane node (`cp2`) in a 3-node stacked-etcd `kubeadm` cluster?</summary>

2 of 3 `etcd` members (`cp1` and `cp3`) are still alive, so the cluster keeps Raft quorum at `2/3`. Replace `cp2` in three steps.

1. Delete the dead Kubernetes Node object with `kubectl delete node cp2`.
2. Connect to `etcd-cp1` and run `etcdctl member list` to find the dead `cp2` member ID. Then remove that member from the Raft cluster with **`etcdctl member remove <cp2-member-id>`**. On older versions, also clean up its entry in the `kubeadm-config` `ClusterStatus`, if one is present.
3. Provision a fresh replacement host. Run `sudo kubeadm init phase upload-certs --upload-certs` on `cp1`, then join the new node with `sudo kubeadm join ... --control-plane --certificate-key <key>`.
</details>

<details>
<summary>21. Why does a Service of type LoadBalancer stay pending on bare metal, and what two parts must exist before an external IP appears?</summary>

Kubernetes creates the Service and picks a cluster address on its own. The external IP comes from a separate controller that asks an outside system for an address. On a cloud, the cloud provider's controller does that. On bare metal, nothing does it unless you install a tool such as MetalLB. The Service then waits for ever, and the event log does not explain why. Two parts must exist: a load balancer controller, and a pool of free addresses that the controller may hand out.
</details>

<details>
<summary>22. What is the difference between MetalLB Layer 2 mode and BGP mode, and when do you pick each one?</summary>

- **Layer 2 mode:** One node at a time answers ARP for each external IP. If that node fails, another node takes over. It needs no router configuration, so it suits a flat lab network or a team that cannot change the router.
- **BGP mode:** Each node announces the external IPs to a router with BGP. Traffic can spread across several nodes, and the router handles the choice of path. It needs the network team to configure the peer and accept the routes.
</details>

<details>
<summary>23. Why must the MetalLB address pool stay clear of the API VIP and of the DHCP range?</summary>

If the pool includes an address that another machine already holds, two machines answer for the same IP. Clients see the address flap between machines, and connections break in ways that look random. The API VIP is one of those addresses, so keep it out of the pool. DHCP hands out addresses on its own schedule, so a pool that overlaps its range can give one address to two devices.
</details>

<details>
<summary>24. Compare local PVs, Rook-Ceph and NFS CSI for storage on bare metal. Which one survives the loss of a node, and why?</summary>

- **Local PV:** Data sits on one node's disk. If that node dies, the volume is unavailable until the node returns or the data is restored. It does not survive a node loss by itself.
- **Rook-Ceph:** Data is spread across several nodes with replication. It survives the loss of a node if the cluster has enough nodes and disks to keep its protection. It needs real operations effort.
- **NFS CSI:** The data lives on the NFS server, not the node. A node loss does not lose data, but the NFS server is a single point of failure unless you make it redundant.
</details>

<details>
<summary>25. Why does an immutable node image reduce join failures compared with installing packages at join time?</summary>

A join that installs packages depends on the network, on the package repositories being up, and on each package install succeeding. Any one of those can fail, and the join takes minutes. An immutable image has every package already in place when the machine boots. The join then needs only the bootstrap step, which is short and easy to test once at build time.
</details>

<details>
<summary>26. Why does an air-gapped kubeadm install need the sandbox image and the CNI images mirrored, and not only the control-plane images?</summary>

Every pod on a node needs the pause sandbox image to start, and the runtime pulls it from the configured location. The CNI pods, the CoreDNS pods and the add-on pods each need their own images as well. If only the control-plane images are mirrored, the first pod on each node fails with an image pull error, and the network plugin cannot start. Mirror every image the cluster uses, and point each manifest at the mirror.
</details>

<details>
<summary>27. Why does CoreDNS loop when the kubelet copies the node's `/etc/resolv.conf` that points to 127.0.0.53, and how do you fix it?</summary>

Inside a pod, the address 127.0.0.53 refers to the pod's own network namespace, not the node's systemd-resolved stub. CoreDNS forwards queries to that address, and the query lands back on CoreDNS. The loop plugin detects the cycle and CoreDNS crashes. The fix is to point the kubelet's `resolvConf` setting at the upstream resolver file, usually `/run/systemd/resolve/resolv.conf`, so CoreDNS forwards to the real upstream servers.
</details>

<details>
<summary>28. Why must the clock on every node be synced before you build the cluster, and which symptoms point to clock skew?</summary>

Certificates have a valid-from and a valid-until date. A node whose clock runs behind sees a certificate as not yet valid, and it fails every handshake with the nodes whose clocks are right. etcd uses timing to decide when a member has failed, so skew can trigger false failovers. Symptoms include x509 "not yet valid" errors, TLS failures that come and go, and members that flap. Check with `chronyc tracking` and `timedatectl status`.
</details>

<details>
<summary>29. Why does a GPU pod that asks for `nvidia.com/gpu: 1` stay Pending when the node shows zero allocatable GPUs, and which two checks find the cause?</summary>

The scheduler places a pod only on a node that reports enough allocatable units of the requested resource. The device plugin reports the GPU count to the kubelet, and the kubelet puts it into the node's allocatable list. Zero allocatable means the plugin is missing or failing, or the driver and toolkit are broken below it. Check the device plugin pod on that node, and check `nvidia-smi` and the containerd runtime configuration on the host.
</details>

<details>
<summary>30. Why does a cordon followed by a drain come before a node is powered off, and what breaks if you skip it?</summary>

Cordon stops new pods from landing on the node. Drain moves the existing pods to other nodes and respects disruption budgets, so each workload keeps its minimum number of running copies. Powering off first cuts off the pods mid-write, and it can drop a replica that a budget expected to keep. The cluster then reschedules those pods after the failure, not before it, so the service dips.
</details>
