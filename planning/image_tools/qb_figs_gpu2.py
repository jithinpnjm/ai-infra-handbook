import sys; sys.path.insert(0,'planning/image_tools')
from qbkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# ---- training
s=Svg(1500,800,'Training on many GPUs: how the work is split')
s.text(40,90,'ONE TRAINING STEP (every GPU repeats this thousands of times)',size=20,bold=True,fill='#2b6cb0')
st=[('1 Load batch','data loader reads\nand prepares data','grey'),('2 Forward','compute the\nprediction and loss','blue'),('3 Backward','compute gradients','blue'),('4 All-reduce','GPUs average gradients\nover NCCL (network!)','orange'),('5 Optimizer','update the weights','green')]
x=30
for i,(t,d,c) in enumerate(st):
    s.box(x,110,260,120,[t]+d.split('\n'),c,size=19,bold_first=True)
    if i<4: s.arrow(x+260,170,x+288,170)
    x+=288
s.text(40,290,'THREE WAYS TO SPLIT THE JOB',size=20,bold=True,fill='#2b6cb0')
s.box(30,310,460,230,['Data parallel (DDP)','Every GPU holds the full model.','Each GPU gets different data.','Gradients are averaged (all-reduce).','Use when the model fits on one GPU.'],'green',size=19,bold_first=True,anchor='start')
s.box(520,310,460,230,['Sharded (FSDP / ZeRO)','Weights, gradients and optimizer','state are split across GPUs.','Gathered only when needed.','Use when the model does not fit.'],'orange',size=19,bold_first=True,anchor='start')
s.box(1010,310,460,230,['Model parallel (tensor, pipeline)','Split the layers or the matrices','across GPUs (inside a node: NVLink).','Used for the very largest models.','Needs the fastest links.'],'purple',size=19,bold_first=True,anchor='start')
s.text(40,590,'WHAT THE SRE CARES ABOUT',size=20,bold=True,fill='#c05621')
s.box(30,610,460,150,['Network','All-reduce each step: slow link or','bad NIC slows every GPU.'],'red',size=19,bold_first=True,anchor='start')
s.box(520,610,460,150,['One dead rank = hung job','All ranks must be alive.','Restart from the last checkpoint.'],'red',size=19,bold_first=True,anchor='start')
s.box(1010,610,460,150,['Checkpoints','Save often; a failed node should','cost minutes, not the whole run.'],'red',size=19,bold_first=True,anchor='start')
s.save(O+'qb-gpu-training.svg')
# ---- inference
s=Svg(1500,820,'Inference serving: one request, from client to tokens')
fl=[('Client','sends a prompt','grey'),('Gateway / LB','auth, rate limit,\nroute to a replica','orange'),('Server (vLLM)','queue, then batch\nwith other requests','blue'),('Prefill','read the whole prompt\n(compute-bound)','purple'),('Decode','one token at a time\n(memory-bound)','green')]
x=30
for i,(t,d,c) in enumerate(fl):
    s.box(x,100,260,130,[t]+d.split('\n'),c,size=19,bold_first=True)
    if i<4: s.arrow(x+260,165,x+288,165)
    x+=288
s.box(30,260,700,150,['KV cache (GPU memory)','Decode needs the attention data of every earlier token.','It is stored per request in GPU memory and grows with','prompt length and concurrent users. It sets the capacity.'],'blue',size=19,bold_first=True,anchor='start')
s.box(760,260,710,150,['Batching','Continuous batching adds new requests into the batch','every step, so the GPU stays busy. Bigger batch means','more throughput but higher latency per user.'],'green',size=19,bold_first=True,anchor='start')
s.text(40,460,'WHAT TO MEASURE',size=20,bold=True,fill='#2b6cb0')
m=[('TTFT','time to first token\n(prefill + queue)','blue'),('Inter-token latency','gap between tokens\n(decode speed)','blue'),('Tokens per second','throughput per GPU\nand per cluster','green'),('Queue depth','waiting requests,\nthe scale-out signal','orange'),('KV cache use','near 100 percent\nmeans rejections','red')]
x=30
for t,d,c in m:
    s.box(x,480,270,120,[t]+d.split('\n'),c,size=19,bold_first=True); x+=288
s.box(30,630,1440,160,['Typical failures','Slow first token: long queue or large prompts. Slow tokens: batch too big or GPU throttled. Out-of-memory: KV cache or model too large for the GPU.','Errors under load: queue full, no autoscaling, one bad replica. Fix with p95/p99 alerts, queue-depth autoscaling, canary rollouts and quick rollback.'],'grey',size=18,bold_first=True,anchor='start')
s.save(O+'qb-gpu-inference.svg')
# ---- monitoring
s=Svg(1500,860,'GPU monitoring: what to watch and how to read it')
pipe=[('GPU + driver','nvidia-smi, NVML','grey'),('DCGM','health, errors,\ndiagnostics','blue'),('dcgm-exporter','metrics on /metrics','orange'),('Prometheus','stores, evaluates\nalert rules','purple'),('Grafana, alerts','dashboards,\nand pages','green')]
x=30
for i,(t,d,c) in enumerate(pipe):
    s.box(x,95,260,120,t.split('\n')+d.split('\n'),c,size=19,bold_first=True)
    if i<4: s.arrow(x+260,155,x+288,155)
    x+=288
s.text(40,265,'THREE NUMBERS THAT MISLEAD',size=20,bold=True,fill='#c05621')
s.box(30,285,460,215,['GPU-Util','Only means a kernel was running.','A hung job can show 100 percent.','Also read memory bandwidth,','power, and tokens or samples/s.'],'orange',size=19,bold_first=True,anchor='start')
s.box(520,285,460,215,['Memory used','A server such as vLLM reserves','most GPU memory at start, so 90','percent is normal. Alert on real','OOM and cache pressure instead.'],'orange',size=19,bold_first=True,anchor='start')
s.box(1010,285,460,215,['Clocks','Idle GPUs lower the clock on','purpose. Low clock only matters','under load: check throttle reasons','(power, thermal) with nvidia-smi -q.'],'orange',size=19,bold_first=True,anchor='start')
s.text(40,550,'XID ERRORS IN dmesg: TRIAGE BY NUMBER',size=20,bold=True,fill='#c53030')
s.box(30,570,460,170,['Tier 1: watch','63, 92: memory self-repair or','single-bit ECC. Track the rate.','45 is a symptom: read the','earlier Xid.'],'green',size=19,bold_first=True,anchor='start')
s.box(520,570,460,170,['Tier 2: restart the job','13, 31, 43, 94: usually an','application or one-off fault.','Restart the process; escalate','if it repeats.'],'yellow',size=19,bold_first=True,anchor='start')
s.box(1010,570,460,170,['Tier 3: drain the node','48 (uncorrectable ECC), 64, 79','(GPU fell off the bus).','kubectl drain or Slurm drain,','run dcgmi diag -r 3, replace.'],'red',size=19,bold_first=True,anchor='start')
s.text(40,790,'Remember: alert on ECC/Xid errors, temperature and throttling, not on utilisation alone.',size=19,bold=True)
s.save(O+'qb-gpu-monitor.svg')
