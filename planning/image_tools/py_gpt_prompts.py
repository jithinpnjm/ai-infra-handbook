import json,re,sys
q=json.load(open('planning/python_queue.json'))
T=("Create ONE highly detailed, colourful infographic, landscape 16:9, polished beginner-friendly cheat-sheet poster for learning Python. "
"Dark navy title bar with the chapter tag and subtopic title, a Goal box top right, 6 to 8 rounded coloured panels with small icons and mini diagrams, one flow diagram, "
"a dark Code panel with real runnable Python lines and the exact printed output, a Common mistakes panel (symptom, cause, fix) and a Key takeaways bar at the bottom. "
"Large readable text, exact spelling and exact Python syntax, consistent colour coding, no overlapping, no filler, simple words for a total beginner. Topic: ")
def prompt(x):
    h=re.sub(r'^## \d+\.\d+ ','',x['head']);n=int(x['ch'])
    return T+"Python %d, Subtopic: %s. Section %s of %s in the ai-infra-handbook repo."%(n,h,x['head'][3:].split()[0],x['file'])
if __name__=='__main__':
    print(prompt(q[int(sys.argv[1])]))
