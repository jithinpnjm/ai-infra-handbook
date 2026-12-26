---
id: "tr-k8s-07"
title: "Bare-metal Kubernetes with kubeadm"
sidebar_label: "7. Bare-metal Kubernetes"
sidebar_position: 7
description: "What managed Kubernetes hides, and how to build, join, network, expose and troubleshoot a bare-metal cluster with kubeadm, including HA control planes, MetalLB, node lifecycle, with console cases."
---

# Bare-metal Kubernetes with kubeadm

Most engineers learn Kubernetes on a managed service. The provider builds the control plane, runs the database behind it, and gives you a load balancer when you ask for one. Those services make the first cluster easy. They also hide the parts that break on a bad day.

This chapter covers the other side. On bare metal, you own every layer. You pick the operating system, prepare each machine, start the control plane, choose the network plugin, provide the load balancer and the storage, and decide how the machines are replaced. The interview round will probe this, because a GPU cluster in a colocation site or on-premises almost never has a managed control plane behind it.

Each part starts with plain definitions, then the theory. Treat each output you see as something to check against your own machines.

## Basics before you start

In simple words, bare metal means a physical server with no hypervisor under it. You install the operating system straight onto the hardware, and you run the cluster on those machines. The word "bare" means nothing sits between the machine and your software.

A few terms come up in every part of this chapter.

- **Control plane.** The set of components that decide what runs where. It includes the API server, the scheduler, the controller manager and etcd.
- **Node.** A machine that runs pods. A worker is a node that runs your workloads. A control-plane node runs the control plane.
- kubelet. The agent on each node. It starts the containers that the control plane asks for, and it reports back.
- kubeadm. The command-line tool that builds the control plane and joins nodes. It writes the files and starts the components.
- **CNI.** The Container Network Interface. It is the standard way a network plugin gives each pod an address.
- etcd. The database that stores every object in the cluster. Only the API server talks to it.
- **Virtual IP (VIP).** One address that moves between machines. Clients use it, and the machine that holds it answers.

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

### How it fails

1. A cluster is built with no endpoint name for the API. Adding control-plane nodes later means editing certificates and every kubeconfig. Check the endpoint in `kubeadm-config` before the first join, and set it at init.
2. Teams assume a managed-service habit still applies. They expect a cloud load balancer to appear for a Service. On bare metal the Service stays pending until a load balancer tool is installed. Check the Service events, then the load balancer tool.
3. A second availability zone is really the same power feed. One failure takes out every control plane node at once. Check the physical layout, not only the subnets.
4. A bare-metal rebuild takes a day because nothing was written down. Keep the version matrix, address ranges and the bring-up steps in Git, so the next build is a repeat and not a rediscovery.

## 2. Plan the cluster

![Plan the cluster and prepare nodes](/img/tr/k8s-07/05-plan-and-prepare.jpg)

*Figure 7.2.1. Network plan, API endpoint, CNI choice, node preparation checklist and required ports.*

### Basics before you start

In simple words, planning means choosing the things you cannot easily change later. Address ranges, the API name and the network plugin are three of them. Changing them after the cluster is busy means a rebuild, or at least a long migration.

Two terms appear here. A CIDR is a block of IP addresses, written as a network address and a prefix length, such as `10.244.0.0/16`. The prefix length says how many addresses the block holds. A `/16` holds 65,536 addresses. A subnet is a smaller block carved from a larger one.

A tiny example. Your office network uses `10.0.0.0/24`. You choose the pod network `10.244.0.0/16` and the Service network `10.96.0.0/12`. None of the three blocks overlap. If the pod network overlapped the office network, a packet for a laptop on the office network could be sent into the cluster instead.

### 2.1 Pod CIDR and Service CIDR

The pod CIDR gives each pod an address. The Service CIDR gives each Service a stable virtual address. A Service address is virtual, which means no machine owns it. The proxy on each node rewrites traffic sent to that address. Those two ranges must not overlap with node networks, VPNs or each other.

Size the pod CIDR for the largest cluster you expect. The control plane gives each node a slice of the pod CIDR, often a `/24` for each node. A `/16` gives 256 slices, so it covers a cluster of up to 256 nodes.

### 2.2 CNI choice

The CNI plugin is the software that gives each pod its network. Three common choices are Calico, Cilium and Flannel. Part 4 explains how to install each one and how to choose. Some CNIs need specific pod CIDRs or kernel features, so check them against the CIDR plan above.

### 2.3 Runtime

Use containerd with the systemd cgroup driver, as covered in Part 3. A cgroup is a Linux feature that limits how much CPU and memory a group of processes may use. The cgroup driver decides who manages those limits. The kubelet and the runtime must agree on the driver, or the node becomes unstable.

### 2.4 Control plane endpoint

Set `--control-plane-endpoint` at init if you will ever add control-plane nodes. The endpoint is the name or address that every node and every client uses to reach the API server. Changing it later is painful, because it is written into many files, including certificates and kubeconfigs.

Use a DNS name that points at a VIP, not a single node's address. A VIP is an address that moves between machines, so the name keeps working when one control-plane node is gone. Part 6 covers the VIP in full.

### 2.5 Identifiers and network ports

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

### 3.1 Disable swap

```bash
# 3. Disable swap (kubelet refuses to start with swap enabled by default)
sudo swapoff -a
sudo sed -i.bak '/\sswap\s/ s/^/#/' /etc/fstab
# (Swap support exists as a feature gate (NodeSwap); keep it off for GPU/ML nodes unless you have a reason.)
```

The first command turns swap off now. The `sed` line comments out the swap entry in `/etc/fstab`, so swap stays off after a reboot. A backup of the file is saved with the `.bak` suffix.

Swap breaks an assumption that Kubernetes depends on. Kubernetes schedules by reserving memory for each pod, and it assumes that the memory it promised is real RAM. A pod can look healthy while the kernel quietly moves its memory to disk. Then latency spikes with no clear cause. Newer Kubernetes releases have a feature gate for swap, named NodeSwap. Keep swap off for GPU and machine learning nodes unless you have a clear reason to turn it on.

### 3.2 Kernel modules

```bash
# 4. Kernel modules
cat <<EOF | sudo tee /etc/modules-load.d/k8s.conf
overlay
br_netfilter
EOF
sudo modprobe overlay && sudo modprobe br_netfilter
```

The `overlay` module provides the union filesystem that container images are built from. A union filesystem stacks several layers into one view. The `br_netfilter` module makes bridged network traffic pass through the iptables rules. The file in `/etc/modules-load.d/` loads both modules at each boot. The `modprobe` line loads them now.

### 3.3 Sysctls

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

### 3.4 Container runtime (containerd)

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

The sandbox image is the small pause container that holds each pod's network namespace. A network namespace is a private copy of the network stack for one group of processes. In a network with no internet access, point the sandbox image at a private mirror.

To check the runtime, run `sudo crictl info`. It prints the runtime status and the configuration it loaded. Look for `SystemdCgroup` set to true in the output, and for a ready status on the runtime.

### 3.5 Kubernetes packages and version holds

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

### 3.6 Static pods and the control plane

A **static pod** is a pod that the kubelet runs from a file on disk, not from the API. The static manifests used to start a cluster should hold only the essential control plane components: etcd, the API server, the scheduler and the controller manager. Custom static pods are allowed, but keep that list short. Include only pods that must run before the API is up. Anything that can wait for the API should be installed through it.

The reason is management. A pod created from a static manifest can be changed only by editing that file on the machine's disk. That is much harder to automate than an object you can change through the API.

With kubeadm, which is strongly recommended, the static manifests for the control plane, etcd included, are created when a control-plane node is initialized with `kubeadm init`. Pass any flags you need for these components through a kubeadm config file. The bootstrap tool can write a templated config file for you.

Avoid editing the static pod manifests directly through your bootstrap tool. If you really need to, you can split manifest creation and cluster initialization into separate kubeadm steps, which gives you a chance to inject a change. Do that only when the change matters and cannot be expressed in the kubeadm config. A simpler bootstrap is more robust, faster, and less likely to break with Kubernetes version upgrades.

kubeadm also generates self-signed certificates for the connections between control plane components. A self-signed certificate is one that the cluster's own CA signs, not a public authority. Leave those alone. If your security rules demand your corporate CA as the source of trust, you can use it, but you must then be able to automate getting the intermediate authority. The self-signed CA is valid only for the control plane of a single cluster.

### How it fails

1. A node reboots and the kubelet refuses to start, because swap came back. The running system was fixed, but `/etc/fstab` was not. Check `swapon --show` and the fstab entry.
2. Pods can reach each other on one node, but Services fail. The bridge sysctl was never set. Check `sysctl net.bridge.bridge-nf-call-iptables`, and load the modules.
3. A security update upgrades kubelet on one worker. The worker reports a version the rest of the cluster does not match. Check `apt-mark showhold`, and check the kubelet version on each node with `kubectl get nodes -o wide`.
4. containerd runs with the default cgroup driver, so the kubelet and the runtime disagree. Resource numbers look wrong, and the kubelet logs a cgroup mismatch. Check `SystemdCgroup` in the containerd config.
5. A node is cloned from a template, and the clone keeps the same machine ID. The cluster sees one machine where there should be two. Check the identifiers (hostname, MAC address, product_uuid) on each node.

## 4. Initialise the first control plane and install a CNI

### Basics before you start

In simple words, `kubeadm init` is the command that creates a new cluster on the first control-plane machine. It creates the keys, the configuration files and the control plane components, in a fixed order. Then it prints the commands you need next.

A tiny example makes the order clear. The API server needs a certificate before it can start. The certificate needs a certificate authority first. The kubelet can start the API server only after it has the manifest for it. Each step depends on the one before it.

The network plugin is a separate step. After init, the control plane runs, but the nodes have no network yet. The node reports NotReady until the plugin is installed. That is expected, and you fix it in section 4.4.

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

One version note matters here. The file above uses the `v1beta4` format of the kubeadm configuration, which needs a recent kubeadm release (1.31 or later, as far as this chapter knows). The same file pins Kubernetes 1.30.4, so the two do not match as written. If you pin 1.30, use the `v1beta3` format instead. In that format, `kubeletExtraArgs` is a map of key and value pairs, not a list of name and value pairs. Check the kubeadm release notes for your version before you copy the file.

### 4.2 Run kubeadm init

![Bare metal bring-up with kubeadm](/img/tr/k8s-07/01-kubeadm-bringup.jpg)

*Figure 7.4.1. Node prerequisites, kubeadm init, installing a CNI, kubeadm join, and what NotReady means at each step.*

Pull the control-plane images first, then run `kubeadm init` against the file and log its output. Pulling first means the init step does not stall on a slow download halfway through. The logged output is the record of what happened if something fails later. The last lines copy the admin kubeconfig into your home directory, so `kubectl` can reach the cluster as your user.

```bash
sudo kubeadm config images pull --config kubeadm-config.yaml        # pre-pull control-plane images
sudo kubeadm init --config kubeadm-config.yaml --upload-certs 2>&1 | tee kubeadm-init.log
mkdir -p $HOME/.kube
sudo cp -i /etc/kubernetes/admin.conf $HOME/.kube/config && sudo chown $(id -u):$(id -g) $HOME/.kube/config
kubectl get nodes         # cp1 NotReady until a CNI is installed
```

On a fresh install, `kubectl get nodes` shows cp1 as NotReady. That is expected until you install a CNI. The node is running, and the API answers, but the node has no network yet, so it reports itself as not ready. If you see NotReady and nothing else, you are on track. If you see anything about a failed init, go to the troubleshooting guide in Part 9 before you try again.

The `--upload-certs` flag stores the control-plane keys in the cluster for a short time, so other control-plane nodes can join. The output prints a certificate key for that purpose. Keep it safe, because it expires after two hours.

### 4.3 Look at what init produced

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

### 4.4 Install a CNI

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

### 4.5 Choosing a CNI: Calico, Cilium or Flannel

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

### 5.3 Verify the cluster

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
kubectl top nodes                                          # needs metrics-server installed
```

Start with the first three lines. They ask whether each node is Ready, whether every system pod runs, and whether the API server reports itself healthy. The next block tests the data path. A pod runs, a Service exposes it on a node port, and you reach it from outside the cluster. The deployment spreads four replicas across the workers, so the wide output shows whether the scheduler used more than one node.

The DNS check runs a throwaway pod that asks the cluster to resolve `kubernetes.default`. The netshoot check does the same for a Service name, and it proves that the request leaves one pod and reaches another. The `--rm` flag deletes the pod when it ends. The last line depends on metrics-server.

Turn these checks into a smoke test you can rerun. A smoke test is a quick check that the basics work. Use this list: all nodes Ready; all kube-system pods Running; DNS resolves; pod-to-pod works across nodes; the Service ClusterIP and NodePort answer; and a PVC binds, after you install a storage provisioner. Rerun the set after every change, because a change that breaks DNS will not announce itself.

### How it fails

1. The join token expired after 24 hours. The join fails with a message about an invalid token. Create a new token with `kubeadm token create --print-join-command`.
2. The CA hash is wrong, or the endpoint name does not resolve. The join stops with a message about the identity of the API server. Check the hash with the openssl command in section 5.1, and check the name with `getent hosts k8s-api.lab.local`.
3. The worker joins and shows Ready, but `kubectl logs` fails for every pod on it. The serving CSRs were never approved. Run `kubectl get csr` and approve the pending requests.
4. The smoke test passes on one node, and cross-node pod traffic fails. The CNI overlay port is blocked, or the MTU is wrong. Check the port table in Part 2.
5. A DNS check fails, and everything else passes. CoreDNS is stuck Pending or crash-looping. Check the CoreDNS pods and the node's resolver setup (the systemd-resolved stub address 127.0.0.53 is the classic cause).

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

![HA control plane on bare metal](/img/tr/k8s-07/02-ha-control-plane.jpg)

*Figure 7.6.1. Stacked etcd, kube-vip API VIP, quorum behaviour and replacing a dead control-plane node.*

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

### 6.3 Join additional control-plane nodes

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

### 6.4 Verify etcd membership and API availability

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

### 6.5 Replacing a lost control-plane node

Here is the order in more detail for a stacked three-node cluster where cp2 has failed for good.

1. **Confirm quorum.** Check that cp1 and cp3 are healthy. Two of three members is a quorum, so the cluster still works. Check the etcd member list from cp1.
2. **Remove the dead node.** Delete the dead Node object with `kubectl delete node cp2`. Then find the dead member's ID in the member list and remove it with `etcdctl member remove <cp2-member-id>`. Older releases may also keep an entry for the dead member in the `kubeadm-config` ConfigMap. Clean that up if it is present.
3. **Add the replacement.** Provision a fresh host with the same preparation as the others. Run `kubeadm init phase upload-certs --upload-certs` on cp1 to get a new certificate key, and join the new node with `kubeadm join ... --control-plane --certificate-key <key>`.
4. **Verify.** Check the member list again, and confirm three started members.

First, confirm that cp1 and cp3 are healthy. Two of three members is a quorum, so the cluster still works. Check the etcd member list from cp1. Delete the dead Node object with `kubectl delete node cp2`. Then find the dead member's ID in the member list and remove it with `etcdctl member remove <cp2-member-id>`. Older releases may also keep an entry for the dead member in the `kubeadm-config` ConfigMap, and you should clean that up if it is present.

The order between deleting the Node object and removing the etcd member is a choice, and both orders appear in practice. The rule that does not change is that you never let the cluster drop below quorum while you work. Never add a new member while the old dead one still counts in the vote.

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

![MetalLB on bare metal](/img/tr/k8s-07/03-metallb.jpg)

*Figure 7.7.1. Why a LoadBalancer Service stays Pending, how MetalLB assigns and announces an IP, and failover.*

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

### How it fails

1. A Service of type LoadBalancer stays pending on a bare-metal cluster. No load balancer tool is installed, or its pool has no free addresses. Check the MetalLB pods and the pool, then look for an exhausted range.
2. The address is assigned, but nothing answers. In Layer 2 mode, the ARP reply is blocked, or the pool overlaps another host. Check `ip neigh` on a client, and check the pool against the network.
3. The pool overlaps the API VIP or DHCP. Two machines claim the same address, and traffic flaps. Keep the pool clear of the VIP and of the DHCP range.
4. In BGP mode, the Service has an address, but the router does not show the route. The peer settings do not match on one side. Check the AS numbers and the peer address on both ends.
5. Ingress works from inside the cluster, and fails from outside. The external IP is on the wrong network, or a firewall blocks the port. Check the Service's EXTERNAL-IP and test it from outside the cluster.

## 8. Node OS, provisioning and lifecycle

### Basics before you start

In simple words, node lifecycle is the path a machine follows. It starts as a bare server, then it gets an operating system, joins the cluster, runs work, gets repaired or updated, and is finally removed. On a cloud, an autoscaler starts and deletes virtual machines for you. On bare metal, you must build that path yourself.

Three terms come up here. PXE, which stands for Preboot Execution Environment, is a way for a server to boot over the network. A BMC, or baseboard management controller, is a small computer inside a server that lets you power it on, off or reinstall it over the network. IPMI and Redfish are two standard ways to talk to a BMC.

A tiny example. A new GPU server arrives in a rack. Its BMC is plugged into the management network. Your provisioning tool tells the BMC to power the machine on and boot it from the network. The machine installs the OS image, and the bootstrap tool joins it to the cluster, all without a person at a keyboard.

The lifecycle steps for replacing and draining nodes are covered in the operations chapter of this round. This part covers the parts that happen before a node joins the cluster.

### 8.1 Cordon, drain and replace

The operations chapter of this round covers cordon, drain, uncordon and node replacement in full. The short version is this. Cordon marks a node so no new pods land on it. Drain moves the existing pods off it, and it respects disruption budgets. Replace means you build a new node from the image and retire the old one. Do the drain before you power the old machine off, so that no pod is cut off in the middle of a write.

### How it fails

1. A new worker takes ten minutes to join, because it installs packages at join time. The autoscaler gives up before the node is ready. Move the packages into the machine image.
2. A PXE install boots the wrong image, because the boot order points at the disk. Check the BMC boot setting, and check the DHCP options that point at the boot file.
3. Two nodes built from one image have the same machine ID. The cluster sees one machine. Regenerate the machine ID on first boot, and check the identifiers in Part 3.
4. An image build passes, but a patch breaks the kubelet on every node that updates. Pin the versions in the image, and test the new image on one node before the rest.
5. A Cluster API machine is replaced, but the Node object stays in the cluster as NotReady. The old Node was not removed. Delete the stale Node object after the machine is gone.

## 9. Bring-up troubleshooting guide

### Basics before you start

In simple words, bring-up is the first few hours of a new cluster, before it runs real work. Troubleshooting bring-up means finding out which layer is broken, and fixing that layer first. The layers, from bottom to top, are the clock, the kubelet, the container runtime, the network plugin, DNS and then Services.

A tiny example. A node is NotReady. The clock is fine, the kubelet runs, and the runtime starts containers. The network plugin is missing, so the node is not ready. Fixing the CoreDNS pods first would waste time, because they are waiting on the network.

Read each symptom below as a starting point. Most rows point at one layer. A failure at a lower layer makes every upper layer look broken too.

### 9.1 Symptoms and first checks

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
| Stuck node after `kubeadm reset` | Leftover CNI config, iptables rules, etcd data, kubelet state | The reset sequence in section 9.7 |

The most common causes are the kubelet, the CNI, DNS, certificates, time and etcd. Read the table as a set of starting points. You will often need one more check to be sure.

### 9.2 Kubelet not starting, and the cgroup driver

A kubelet that will not start usually leaves a clear message in its journal. Read the journal with `journalctl -u kubelet -n 100 --no-pager` before you change anything. The most common causes are swap on, a missing kernel module, a wrong runtime socket and a cgroup driver mismatch.

A cgroup driver mismatch means the kubelet and containerd use different drivers for resource limits. The kubelet refuses to start, and the message says the kubelet cgroup driver is different from the runtime cgroup driver. The exact wording changes between versions, so search the message text, not the words in this chapter. The fix is to set the same driver in both places. Use `systemd` in the kubelet configuration and `SystemdCgroup = true` in the containerd configuration, then restart containerd and the kubelet.

```bash
journalctl -u kubelet -n 100 --no-pager
grep SystemdCgroup /etc/containerd/config.toml
sudo systemctl restart containerd && sudo systemctl restart kubelet
```

### 9.3 Node NotReady with no CNI

When a node is NotReady and the kubelet log says the CNI config is uninitialized, the network plugin is missing or has not started. Check `/etc/cni/net.d` on the node. If the directory is empty, the plugin's pod has not written its config yet, or it never ran there. Check the CNI pods on that node. If they are crash-looping, read their logs. A pod CIDR mismatch between the CNI and the kubeadm config also keeps nodes NotReady.

### 9.4 CoreDNS Pending

CoreDNS stays Pending when no node can run it. On a fresh cluster, the usual reason is that the nodes are NotReady, which hides the pods behind a taint. Fix the node first, and CoreDNS will schedule. If CoreDNS runs but crash-loops, read its logs. A loop message points at the resolver. The DNS section of the services chapter explains the `127.0.0.53` loop and its fix.

### 9.5 Certificates

Certificate problems show up as x509 errors. Read the error for three facts. Which name the client used, which names the certificate lists, and which time the certificate has. A client that uses a name the certificate does not list needs either a new certificate with that name or a change to the client's address. A certificate that is not yet valid points at a clock problem. A certificate that has expired points at renewal. Check the dates with `sudo kubeadm certs check-expiration`. The renewal steps are in the operations chapter of this round.

### 9.6 API VIP flapping

A VIP that flaps moves between control-plane nodes again and again. Clients see the API drop and return. The usual causes are two nodes claiming the same address, an interface name that differs from the one in the manifest, an API server that fails its health check, or slow etcd. Check the interface on each control-plane node with `ip -br addr show`. Look for the VIP on more than one node. Check the kube-vip or HAProxy pod logs, and the lease objects in `kube-system`.

```bash
ip -br addr show
ip neigh | grep 10.0.0.100
kubectl -n kube-system get lease
```

### 9.7 Reset a node

To start over on a node, run this reset sequence. It removes the cluster state on that machine and clears the network rules the cluster created. Each line removes one kind of leftover, so a clean node can take a fresh install.

```bash
sudo kubeadm reset -f
sudo rm -rf /etc/cni/net.d /var/lib/etcd /var/lib/kubelet/* $HOME/.kube
sudo iptables -F && sudo iptables -t nat -F && sudo iptables -t mangle -F && sudo iptables -X
sudo systemctl restart containerd
```

Run the reset only on a lab node, because it removes the cluster state on that machine. On a production node, the same command would remove a live member and its data. Reboot the node after the reset if you also changed the network interfaces.

### How it fails

The symptoms in section 9.1 are the failures. Work upward through the layers. Confirm that the clock is right, then that the kubelet runs, then that the runtime starts containers, then that the CNI gives pods addresses, and only then that DNS and Services work.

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

## Console troubleshooting practice

![Bare metal bring-up: troubleshooting tree](/img/tr/k8s-07/04-bringup-troubleshooting.jpg)

*Figure 7.9.1. Bring-up failures: kubelet, CNI, CoreDNS, certificates, API VIP and node reset, with one command and fix each.*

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

## Checkpoint questions (9)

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
<summary>13. Why does `coredns` enter `CrashLoopBackOff` with `loop ... detected` on Ubuntu nodes running `systemd-resolved`, and how does `kubeadm` / `kubelet` handle it?</summary>

On Ubuntu hosts that run `systemd-resolved`, `/etc/resolv.conf` points to the local stub resolver, **`nameserver 127.0.0.53`**. When `coredns` pods inherit that file from the node to forward external DNS queries, `127.0.0.53` inside the pod's own network namespace points back at the `coredns` pod itself. That creates an endless forwarding loop, which CoreDNS's `loop` plugin catches. The fix is to set `resolvConf: /run/systemd/resolve/resolv.conf` in `KubeletConfiguration`. `kubeadm` detects this automatically when `systemd-resolved` is active at init time.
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
<summary>30. Why does a cordon followed by a drain come before a node is powered off, and what breaks if you skip it?</summary>

Cordon stops new pods from landing on the node. Drain moves the existing pods to other nodes and respects disruption budgets, so each workload keeps its minimum number of running copies. Powering off first cuts off the pods mid-write, and it can drop a replica that a budget expected to keep. The cluster then reschedules those pods after the failure, not before it, so the service dips.
</details>
