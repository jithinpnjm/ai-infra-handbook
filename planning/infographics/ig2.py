"""Dense tall-page layout (ChatGPT-style cheat sheet) on top of ig.py helpers."""
import re, ig
from ig import md, e, term, table, ul, note, bad
PW = 2400
EXTRA = """
.banner{background:#12284c;color:#fff;border-radius:12px;padding:10px 24px;font-size:42px;font-weight:800;margin-top:6px}
.learn{font-size:25px;padding:6px 8px;color:#23334f}
.learn b{color:#12284c}
.cards{display:flex;gap:6px;align-items:stretch}
.card{flex:1;border-radius:12px;padding:10px 10px;text-align:center;font-size:23px;line-height:1.2;color:#10213d}
.card .ic{font-size:46px;line-height:1.1}
.card b{display:block;font-size:27px;margin:2px 0 4px}
.card .n{display:inline-block;background:#12284c;color:#fff;border-radius:50%;width:38px;height:38px;line-height:38px;font-weight:800;font-size:24px}
.page>*,.col>*,.panel>.body>*{flex-shrink:0}
.row{display:flex;gap:16px;min-height:0}
.row>*{min-width:0}
.col{display:flex;flex-direction:column;gap:12px;min-height:0}
.steps{display:flex;flex-direction:column;gap:8px}
.stp{display:flex;gap:10px;align-items:flex-start;background:#eef4ff;border-radius:10px;padding:7px 10px;font-size:23px;line-height:1.2}
.stp .n{flex:none;background:#1f6fd1;color:#fff;border-radius:50%;width:36px;height:36px;line-height:36px;text-align:center;font-weight:800;font-size:22px}
.stp b{display:block;font-size:25px}
.bar{display:flex;border:3px solid #12284c;border-radius:8px;overflow:hidden;font-size:22px;text-align:center}
.bar div{padding:8px 6px}
.tree{font-family:Menlo,monospace;font-size:23px;background:#fffbea;border:2px solid #e6d28b;border-radius:8px;padding:10px 14px;white-space:pre;line-height:1.25}
.menu{background:#101820;color:#e8e8e8;font-family:Menlo,monospace;font-size:22px;padding:12px 16px;border-radius:8px;line-height:1.3;white-space:pre}
.menu .sel{background:#7a3db8;color:#fff}
.keybox{background:#fff4e0;border:3px solid #f0a02e;border-radius:12px;padding:8px 16px;font-size:25px;line-height:1.25}
.keybox b.k{color:#b25e00;font-size:27px;display:block}
.red{background:#fdecec;border:3px solid #d92d20;border-radius:10px;padding:8px 14px;font-size:23px;line-height:1.25}
.red b.k{color:#b42318;font-size:26px;display:block}
h3.s{font-size:27px;color:#12284c;margin:2px 0}
.panel>h2{font-size:29px;padding:6px 16px}
.panel>.body{padding:10px 14px;gap:8px}
table{font-size:22px}th{font-size:22px;padding:5px 8px}td{padding:4px 8px}
li{font-size:23px}
.term{font-size:21px;line-height:1.3;padding:9px 14px}
.tagc{font-size:21px}
.note,.bad{font-size:22px;padding:6px 10px}
"""
def card(n, ic, t, d, bg): return f'<div class="card" style="background:{bg}"><span class="n">{n}</span><div class="ic">{ic}</div><b>{md(t)}</b>{md(d)}</div>'
def cards(items): return '<div class="cards">' + ''.join(card(*i) for i in items) + '</div>'
def steps(items): return '<div class="steps">' + ''.join(f'<div class="stp"><span class="n">{i+1}</span><div><b>{md(t)}</b>{md(d)}</div></div>' for i,(t,d) in enumerate(items)) + '</div>'
def bar(parts):
    return '<div class="bar">' + ''.join(f'<div style="flex:{w};background:{c}">{md(t)}</div>' for t,w,c in parts) + '</div>'
def tree(t): return f'<div class="tree">{e(t.strip(chr(10)))}</div>'
def menu(t, sel=None):
    out=[]
    for l in t.strip('\n').split('\n'):
        out.append(f'<span class="sel">{e(l)}</span>' if sel and l.strip()==sel else e(l))
    return '<div class="menu">'+'\n'.join(out)+'</div>'
def keybox(t, b): return f'<div class="keybox"><b class="k">{md(t)}</b>{md(b)}</div>'
def red(t, b): return f'<div class="red"><b class="k">{md(t)}</b>{md(b)}</div>'
def row(*cols, flex=None):
    f = flex or [1]*len(cols)
    return '<div class="row">' + ''.join(f'<div class="col" style="flex:{x}">{c}</div>' for c,x in zip(cols,f)) + '</div>'
def col(*items): return '<div class="col">' + ''.join(items) + '</div>'
def banner(t, learn): return f'<div class="banner">{md(t)}</div><div class="learn"><b>What you will learn:</b> {md(learn)}</div>'
def small(t): return f'<h3 class="s">{md(t)}</h3>'
def tall_page(title, tag, blocks, out, H=3300):
    ig.W, ig.H = PW, H
    css = ig.CSS.replace('width:2560px','width:%dpx'%PW).replace('height:1440px','height:%dpx'%H)
    css = css.replace('overflow:hidden','overflow:hidden')
    css += EXTRA
    body = f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body><div class="page" style="gap:12px;padding:20px 26px">
<div class="title" style="padding:10px 24px"><h1 style="font-size:46px">{e(title)}</h1><span class="tag" style="font-size:24px">{e(tag)}</span></div>
{''.join(blocks)}</div></body></html>'''
    return ig.render(body, out)

def land_page(title, goal, blocks, out, W2=2700, H2=2330):
    import ig
    ig.W, ig.H = W2, H2
    css = ig.CSS.replace('width:2560px','width:%dpx'%W2).replace('height:1440px','height:%dpx'%H2) + EXTRA + """
.goalbox{border-left:3px solid #6f8fc7;padding-left:18px;font-size:23px;max-width:900px;line-height:1.2;color:#cfe0ff}
.hdr{display:flex;gap:14px;align-items:center}
.g3{display:grid;gap:14px;min-height:0}
.sym{display:flex;align-items:center;gap:8px;background:#eaf1fb;border:2px solid #b9cbe6;border-radius:12px;padding:8px 14px;font-size:22px;line-height:1.15}
.sym .n{flex:none;background:#fff;border:3px solid #1f6fd1;border-radius:50%;width:46px;height:46px;line-height:40px;text-align:center;font-weight:800;font-size:26px}
.sym .a{flex:none;font-size:34px;color:#12284c;font-weight:800}
.sym .r{background:#fff4d6;border:2px solid #e6c36a;border-radius:8px;padding:6px 10px;flex:1}
.final{background:#fff1cf;border:3px solid #f0a02e;border-radius:12px;padding:10px 22px;font-size:32px;font-weight:600}
.final b{color:#12284c}
.mini{display:flex;gap:10px}
.mini>div{flex:1;border:2px solid #b9cbe6;border-radius:10px;padding:6px 10px;font-size:21px;line-height:1.15;background:#fafcff}
.mini b{display:block;font-size:23px;color:#12284c}
.fc{background:#cfe3ff;border:2px solid #7ea4de;border-radius:10px;padding:6px 10px;text-align:center;font-size:22px;line-height:1.15}
.fc b{display:block;font-size:24px}
.fc.y{background:#fff1b8;border-color:#d9b43a;text-align:left}
.tree{font-size:19px;padding:8px 10px}
.dn{text-align:center;font-size:28px;color:#12284c;line-height:1}
.col>*{flex-shrink:0}
"""
    body = f'''<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body><div class="page" style="gap:12px;padding:16px 22px">
<div class="title" style="padding:10px 24px"><h1 style="font-size:44px">{e(title)}</h1><div class="goalbox"><b>Goal:</b> {md(goal)}</div></div>
{''.join(blocks)}</div></body></html>'''
    return ig.render(body, out)
def g3(cols, rows=None, cells=(), style=''):
    return f'<div class="g3" style="grid-template-columns:{cols};{style}">' + ''.join(cells) + '</div>'
def fc(t,d='',y=False): return f'<div class="fc{" y" if y else ""}"><b>{md(t)}</b>{md(d).replace("&lt;br&gt;","<br>")}</div>'
def dn(): return '<div class="dn">&#9660;</div>'
def sym(n, a, b): return f'<div class="sym"><span class="n">{n}</span><div style="flex:1"><b>{md(a[0])}</b><br>{md(a[1])}</div><span class="a">&#10132;</span><div class="r">{md(b)}</div></div>'
def final(t): return f'<div class="final"><b>Key takeaway:</b> {md(t)}</div>'
def mini(items): return '<div class="mini">' + ''.join(f'<div><b>{md(t)}</b>{md(d)}</div>' for t,d in items) + '</div>'
