#!/bin/bash
# usage: fin.sh RESULTFILE NAME.jpg chapterfile.md 'HEAD' 'alt' 'caption'
set -e
python3 /tmp/dec.py "$1" ~/Downloads/GPT-AI-INFRA-IMAGES/$2
cd /Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook
python3 /tmp/ins.py "$2" "$3" "$4" "$5" "$6"
