import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# network basics
s=Svg(1500,860,'Networking in simple words: the postal system of a network')
rows=[('Port','apartment number','which program on the machine (443 = web, 22 = SSH, 53 = DNS)','purple'),('IP address','postal address','which machine on the network (10.0.1.20)','green'),('MAC address','house number on one street','which network card on the local link (aa:bb:cc...)','orange'),('Subnet / mask','the street','machines that can talk directly (/24 = 254 hosts)','blue'),('Gateway / router','the post office','forwards traffic to other streets','red'),('DNS','the phone book','turns names into IP addresses','yellow'),('NAT','a company reception desk','many private addresses share one public address','grey'),('TCP','registered mail','reliable, ordered, handshake first','green'),('UDP','a postcard','fast, no guarantee (DNS, video)','orange')]
y=85
for a,b,c,col in rows:
    s.box(30,y,250,66,a,col,size=21,bold_first=True)
    s.box(290,y,330,66,b,'white',size=19)
    s.box(630,y,840,66,c,col,size=18)
    y+=76
s.box(30,775,1440,70,['Order of events for any connection: DNS (name to IP) -> route (is it my street? else gateway) -> ARP (MAC of next hop) -> TCP handshake -> TLS -> request.'],'grey',size=18,bold_first=True)
s.save(O+'qb-net-simple.svg')
# gpu in k8s
s=Svg(1500,860,'GPUs in Kubernetes: from node drivers to a running pod')
a=[('1  Node','NVIDIA driver\n(nvidia-smi works)','grey'),('2  Container toolkit','lets containers use\nthe GPU devices','blue'),('3  Device plugin','tells kubelet:\nnvidia.com/gpu: 8','orange'),('4  Scheduler','pod asks limits:\nnvidia.com/gpu: 2','purple'),('5  kubelet + runtime','mounts /dev/nvidia*\nand driver libraries','green')]
x=25
for i,(t,d,c) in enumerate(a):
    s.box(x,90,275,150,[t]+d.split('\n'),c,size=18,bold_first=True)
    if i<4: s.arrow(x+275,165,x+290,165)
    x+=290
s.box(30,280,720,260,['GPU Operator (installs it all)','NVIDIA driver, container toolkit, device plugin,','DCGM exporter (GPU metrics for Prometheus),','GPU feature discovery (node labels), MIG manager.','','Simple rule: if kubectl describe node shows no','nvidia.com/gpu under Capacity, the plugin or driver is broken.'],'blue',size=18,bold_first=True,anchor='start')
s.box(780,280,690,260,['Sharing a GPU','Whole GPU: limits nvidia.com/gpu: 1 (default, safest).','MIG: split an A100/H100 into hardware-isolated slices.','Time-slicing: pods take turns on one GPU (no memory isolation).','Request GPUs in limits only (a limit alone is used as the request).','Taint GPU nodes so only GPU jobs land there.'],'green',size=18,bold_first=True,anchor='start')
s.box(30,570,1440,270,['Common failures and the first command','Pod Pending: not enough free GPUs, or no toleration for the GPU taint -> kubectl describe pod (FailedScheduling).','Node shows 0 GPUs: device plugin pod crashed or driver not loaded -> kubectl -n gpu-operator get pods; nvidia-smi on the node.','nvidia-smi fails inside the pod: driver / toolkit version mismatch -> check the runtime class and toolkit logs.','Xid errors in dmesg (GPU fell off the bus, ECC error): drain the node, run DCGM diagnostics (dcgmi diag -r 2), replace if it repeats.','GPU underused: data loading or CPU-bound input, small batch, network wait in NCCL -> DCGM_FI_DEV_GPU_UTIL, nvidia-smi dmon.','Training job hangs after some steps: one rank died or a network path failed -> check NCCL logs, restart the whole job (all ranks must be alive).'],'grey',size=17,bold_first=True,anchor='start')
s.save(O+'qb-gpu-k8s.svg')
# gpu networking
s=Svg(1500,860,'GPU networking: inside a node and between nodes')
s.box(30,90,700,330,'','white')
s.text(50,125,'Inside one server (8 GPUs)',size=22,bold=True,fill='#2b6cb0')
for i in range(8):
    s.box(60+(i%4)*165,150+(i//4)*95,150,70,'GPU %d'%i,'green',size=20,bold_first=True)
s.box(60,350,640,55,'NVSwitch / NVLink: GPU-to-GPU at very high bandwidth','orange',size=18,bold_first=True)
s.box(770,90,700,330,'','white')
s.text(790,125,'Between servers',size=22,bold=True,fill='#6b46c1')
s.box(790,150,300,70,'Server A: 8 GPUs + 8 NICs','blue',size=18,bold_first=True)
s.box(1150,150,300,70,'Server B: 8 GPUs + 8 NICs','blue',size=18,bold_first=True)
s.arrow(940,220,940,285);s.arrow(1300,220,1300,285)
s.box(790,285,660,60,'Leaf / spine switches: InfiniBand or RoCE Ethernet','purple',size=18,bold_first=True)
s.box(790,355,660,50,'One NIC per GPU ("rails") so traffic stays parallel','grey',size=17)
s.box(30,450,1440,390,['In simple words','Training splits work over many GPUs; they must constantly exchange results (all-reduce). Slow links make GPUs wait, so the network decides training speed.','NVLink/NVSwitch: fast links between GPUs in one server.  InfiniBand or RoCE: fast, low-latency links between servers.','NCCL: the library that does GPU collectives (all-reduce); it chooses NVLink inside a node and the network between nodes.','GPUDirect RDMA: the NIC reads and writes GPU memory directly, skipping the CPU and system memory.','RoCE needs a lossless Ethernet (PFC, ECN, correct MTU); InfiniBand is lossless by design. A single bad cable or wrong setting slows the whole job.','','Check: nvidia-smi topo -m (how GPUs and NICs connect)   nvidia-smi nvlink -s   ibstat / ibv_devinfo (port state, rate)   rdma link   ethtool','Test: nccl-tests all_reduce_perf (compare bandwidth with the expected value)   ib_write_bw between two nodes   NCCL_DEBUG=INFO for which path it chose.','Symptoms: low all-reduce bandwidth, one slow node ("straggler"), job hangs, NCCL timeout. Look for link flaps, errors counters, wrong MTU, a NIC running at lower speed.'],'grey',size=17,anchor='start')
s.save(O+'qb-gpu-network.svg')
# slurm
s=Svg(1500,820,'Slurm: how a job runs on a GPU cluster')
st=[('You','sbatch job.sh\nor srun / salloc','grey'),('slurmctld','controller: queue,\nscheduler, accounting','blue'),('Scheduler','picks nodes by priority,\npartition, resources','orange'),('slurmd','daemon on each node\nstarts the job','green'),('Job steps','srun launches tasks;\ncgroups enforce limits','purple')]
x=25
for i,(t,d,c) in enumerate(st):
    s.box(x,90,275,140,[t]+d.split('\n'),c,size=18,bold_first=True)
    if i<4: s.arrow(x+275,160,x+290,160)
    x+=290
s.box(30,270,720,250,['A job script','#!/bin/bash','#SBATCH --job-name=train','#SBATCH --partition=gpu','#SBATCH --nodes=2 --ntasks-per-node=8','#SBATCH --gres=gpu:8','#SBATCH --time=04:00:00','srun python train.py'],'white',size=17,mono=True,anchor='start')
s.box(780,270,690,250,['Commands you must know','sbatch job.sh      submit          scancel JOBID      cancel','squeue -u me      queue (R running, PD pending)','sinfo -N -l      node states      scontrol show job JOBID','scontrol show node NAME      sacct -j JOBID (history)','Node states: idle, mix, alloc, drain, down. drain = no new jobs.','Pending reasons: Resources, Priority, QOSMaxJobs, ReqNodeNotAvail'],'blue',size=17,bold_first=True,anchor='start')
s.box(30,550,1440,260,['Why is my job pending? squeue -j JOBID -o "%R" shows the reason; scontrol show job; sinfo to see free GPUs.','Node in drain or down: scontrol show node NAME shows the Reason (bad GPU, ECC, NHC check failed). Fix, then scontrol update nodename=NAME state=resume.','GPUs are scheduled as GRES (gres=gpu:8). cgroups give each job only its GPUs, CPUs and memory.','Slurm vs Kubernetes: Slurm = batch queue for HPC and training (fixed nodes, gang start, fair share). Kubernetes = long-running services and flexible workloads.','Same Linux underneath: both use cgroups, namespaces (optional in Slurm), the same GPU drivers and the same InfiniBand network.','Multi-node training in Slurm: srun starts one process per GPU on every node; they find each other through MASTER_ADDR / rank variables, then NCCL connects them.'],'grey',size=17,anchor='start')
s.save(O+'qb-slurm.svg')
