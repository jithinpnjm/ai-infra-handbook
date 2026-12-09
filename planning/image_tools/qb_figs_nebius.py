import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
s=Svg(1500,760,'The Nebius SRE loop and what to prepare for each stage')
st=[('CV review','reply in about\n3 business days','grey'),('Recruiter call','background, role fit,\nwhat you have run','blue'),('3 technical\ninterviews','60 to 90 min each,\ndifferent teams','orange'),('Team leader','1 hour: ownership,\nproject deep dive','purple'),('Offer','discussion','green')]
x=30
for i,(a,b,c) in enumerate(st):
    s.box(x,90,262,150,a.split('\n')+b.split('\n'),c,size=19,bold_first=True)
    if i<4: s.arrow(x+262,165,x+292,165)
    x+=292
s.text(40,300,'Inside the technical interviews (one or more of):',size=24,bold=True,fill='#2b6cb0')
items=[('Linux console','slow box triage, logs, files,\nsystemd, network from a shell','green'),('Coding','classic algorithms,\nlog parsing, say it aloud','blue'),('Kubernetes / IaC','pending pods, GPU nodes,\nTerraform plan, PromQL','orange'),('Incident / stress','30 min production incident:\nthink aloud, stay calm','red')]
x=30
for a,b,c in items:
    s.box(x,330,350,130,[a]+b.split('\n'),c,size=19,bold_first=True);x+=362
s.box(30,500,1440,230,['Behaviour they ask for (from the official page): say your thought process aloud, ask for a hint when needed,','offer alternative solutions, review your code before submitting, adjust gracefully if the problem changes.','Method for every question: clarify -> hypothesis -> cheapest check -> evidence -> fix -> prevent.','Order of attack on any broken system: what changed? -> is it user-visible? -> which resource or dependency? -> logs and metrics -> mitigate first, root-cause after.','Nebius publishes no scoring rubric; reports from candidates vary from about 4 to 7 rounds and one week to three months.'],'grey',size=19,anchor='start')
s.save(O+'qb-nebius-loop.svg')
