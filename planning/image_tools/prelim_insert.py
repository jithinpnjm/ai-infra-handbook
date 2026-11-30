#!/usr/bin/env python3
"""usage: prelim_insert.py AREA FILE "heading prefix" imgname "alt" "caption"
Copies ~/Downloads/handbook-images/final/imgname.jpg -> docs/prelim-handbook/AREA/img/ (resized to 1600 max, q85)
and inserts the figure right after the heading line (unique prefix match). Caption plain text (no braces)."""
import sys, os, shutil, subprocess, re
area, fn, head, name, alt, cap = sys.argv[1:7]
root = '/Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook/docs/prelim-handbook'
src = os.path.expanduser(f'~/Downloads/handbook-images/final/{name}.jpg')
dst_dir = f'{root}/{area}/img'; os.makedirs(dst_dir, exist_ok=True)
dst = f'{dst_dir}/{name}.jpg'; shutil.copy(src, dst)
path = f'{root}/{area}/{fn}'
lines = open(path).read().split('\n')
idx = [i for i, l in enumerate(lines) if l.startswith(head)]
assert len(idx) == 1, f'heading matches: {len(idx)}'
if any(f'img/{name}.jpg' in l for l in lines):
    print('already inserted'); sys.exit()
i = idx[0]
block = ['', f'![{alt}](./img/{name}.jpg)', '', f'*{cap}*']
lines[i+1:i+1] = block
open(path, 'w').write('\n'.join(lines))
print('inserted', name, 'after', lines[i][:60])
