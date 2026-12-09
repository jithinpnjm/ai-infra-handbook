import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
s=Svg(1500,820,'The 30-minute coding round: a routine and a clock')
st=[('0-3 min','Clarify','size? empty?\nduplicates? sorted?','blue'),('3-6','Examples','one normal, one edge;\nwrite the expected output','green'),('6-9','Brute force','say it aloud and its cost','orange'),('9-14','Improve','which pattern removes\nthe repeated work?','purple'),('14-24','Code','simple names,\ntalk while typing','grey'),('24-30','Test + cost','trace your example,\nstate time and space','red')]
x=25
for i,(t,a,b,c) in enumerate(st):
    s.box(x,100,225,60,t,c,size=20,bold_first=True)
    s.box(x,170,225,150,[a]+b.split('\n'),c,size=17,bold_first=True)
    if i<5: s.arrow(x+225,245,x+240,245)
    x+=240
s.box(30,360,1440,190,['Rules that earn points: think aloud; give the brute force first; ask for a hint when stuck (say what you tried);','offer an alternative ("a heap also works, but sorting is simpler here"); review the code before saying done; adapt calmly if the input changes.','If stuck: trace the smallest example by hand, solve a smaller version, ask "does a sort or a hash map remove the repeated work?".','Never go silent. A correct slower solution that you explain well beats a silent clever one.'],'grey',size=18,anchor='start')
s.box(30,590,1440,200,['Always say at the end: "Time O(...) because ..., space O(...) because ..." and name the variables (n lines, k distinct IPs).','Edge cases to test every time: empty input, one element, all equal, already sorted, duplicates, very large input, negative numbers, off-by-one at the ends.','Python tools: Counter, defaultdict, deque, heapq, bisect, sorted(key=), set, enumerate, zip, "".join, sys.stdin for input.'],'blue',size=18,anchor='start')
s.save(O+'qb-code-routine.svg')
s=Svg(1500,900,'Pattern picker: what the problem says tells you which tool to use')
rows=[('"how many of each", "most frequent", "top K"','hash map / Counter, then sort or heap','Problems 1, 2, 16'),('"find a pair / has this been seen"','hash map or set (O(1) lookup)','Problems 3, 6'),('"matching brackets", "undo", "nested"','stack','Problem 4'),('"group by something"','dict key = canonical form (sorted letters)','Problem 5'),('"overlapping ranges", "merge"','sort by start, then sweep','Problems 8, 9'),('"longest/shortest substring or window"','two pointers / sliding window','Problems 10, 11, 12, 13'),('"last N", "per minute", "rate limit"','deque of timestamps','Problems 12, 14'),('"least recently used"','OrderedDict (hash map + linked list)','Problem 15'),('"first bad", "sorted, search"','binary search on the answer','Problem 17'),('"dependencies", "order", "cycle"','graph: topological sort (Kahn) or DFS','Problem 18'),('"fewest hops", "shortest path unweighted"','BFS with a queue','Problem 19'),('"count subarrays with sum K"','prefix sums + hash map','Problem 20'),('"percentile", "median"','sort (or heap / two heaps for streams)','Problem 7')]
y=80
for a,b,c in rows:
    s.box(30,y,560,54,a,'blue',size=16)
    s.arrow(590,y+27,625,y+27)
    s.box(625,y+0,560,54,b,'green',size=16)
    s.box(1195,y,275,54,c,'grey',size=15)
    y+=62
s.save(O+'qb-code-patterns.svg')
s=Svg(1500,700,'Two ideas drawn: sliding window and sweep line')
s.text(40,100,'Sliding window: longest run of distinct characters in "abcabcbb"',size=22,bold=True,fill='#2b6cb0')
for i,ch in enumerate('abcabcbb'):
    c='green' if i<3 else 'grey'
    s.box(40+i*80,130,70,70,ch,c,size=30,bold_first=True)
s.text(40,235,'window "abc" = 3. Next "a" repeats: move',size=19)
s.text(40,262,'the left edge past the old "a".',size=19)
s.text(40,289,'Both edges only move forward: O(n).',size=19)
s.box(760,110,700,160,['Template','left = 0','for right, x in enumerate(data):','    while window is invalid: left += 1','    best = max(best, right - left + 1)'],'white',size=18,mono=True,bold_first=False,anchor='start')
s.text(40,340,'Sweep line: maximum concurrent connections from (start, end) pairs',size=22,bold=True,fill='#c2701a')
ev=[('+1',1),('+1',2),('-1',4),('+1',5),('-1',6),('-1',8)]
s.text(40,385,'sessions: (1,6) (2,4) (5,8)  ->  events sorted by time:',size=19)
x=40
cur=0;best=0
for lab,t in ev:
    cur+=int(lab);best=max(best,cur)
    s.box(x,410,200,90,['t=%d  %s'%(t,lab),'running = %d'%cur],'orange' if lab=='+1' else 'blue',size=18,bold_first=True);x+=215
s.box(40,540,1420,130,['Turn each session into two events (+1 at start, -1 at end), sort them, keep a running total, and track the maximum. Here the maximum is 2.','If an end and a start share the same time, decide the rule (does a session ending at t free its slot for one starting at t?) and say it aloud.','Same trick: meeting rooms, peak load, overlapping downtime, concurrent jobs. Cost O(n log n) for the sort.'],'grey',size=17,anchor='start')
s.save(O+'qb-code-window-sweep.svg')
