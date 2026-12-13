#!/usr/bin/env python3
"""Print a heading outline: line number, level, words in that section (until next heading of same or higher level), title.
Usage: outline.py FILE [min_words]"""
import sys,re
f=sys.argv[1]; mn=int(sys.argv[2]) if len(sys.argv)>2 else 0
L=open(f).read().split('\n')
inc=False; H=[]
for i,l in enumerate(L):
    if l.startswith('```'): inc=not inc
    if inc: continue
    m=re.match(r'^(#{1,6}) (.*)',l)
    if m: H.append((i,len(m.group(1)),m.group(2)))
for k,(i,lv,t) in enumerate(H):
    end=len(L)
    for j,lv2,_ in [(h[0],h[1],h[2]) for h in H[k+1:]]:
        if lv2<=lv: end=j;break
    w=sum(len(x.split()) for x in L[i:end])
    if w>=mn: print(f'{i+1:6d} L{lv} {w:7d}w  {"  "*(lv-1)}{t[:90]}')
print('TOTAL words',sum(len(x.split()) for x in L))
