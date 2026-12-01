import sys,shutil,os
img,f,head,alt,cap=sys.argv[1:6]
shutil.copy(os.path.expanduser('~/Downloads/GPT-AI-INFRA-IMAGES/'+img),'static/img/linux-prelims/'+img)
p='docs/prelim-handbook/'+(f if '/' in f else 'linux/'+f)
s=open(p).read(); assert s.count(head+"\n")==1,head
s=s.replace(head+"\n",head+"\n\n![%s](/img/linux-prelims/%s)\n\n*Figure: %s*\n"%(alt,img,cap),1)
open(p,'w').write(s)
