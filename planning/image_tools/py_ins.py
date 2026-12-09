import sys,shutil,os
img,f,head,alt,cap=sys.argv[1:6]
shutil.copy(os.path.expanduser('~/Downloads/GPT-AI-INFRA-IMAGES/'+img),'static/img/python/'+img)
p='docs/part-03-python/'+f
s=open(p).read(); assert s.count(head+"\n")==1,head
s=s.replace(head+"\n",head+"\n\n![%s](/img/python/%s)\n\n*Figure: %s*\n"%(alt,img,cap),1)
open(p,'w').write(s)
