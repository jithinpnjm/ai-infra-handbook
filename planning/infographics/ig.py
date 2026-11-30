"""Programmatic infographic builder: HTML -> PNG (2560 wide) via headless Chrome."""
import html, subprocess, os, sys
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H = 2560, 1440
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{width:%dpx;height:%dpx;background:#f7f9fc;font-family:-apple-system,'Helvetica Neue',Arial,sans-serif;color:#10213d;font-size:30px;line-height:1.28;overflow:hidden}
.page{padding:28px 36px;height:100%%;display:flex;flex-direction:column;gap:20px}
.title{background:#12284c;color:#fff;border-radius:14px;padding:16px 30px;display:flex;justify-content:space-between;align-items:center}
.title h1{font-size:58px;letter-spacing:.3px}
.title .tag{font-size:28px;color:#9fc3ff}
.obj{background:#e6f0ff;border-left:10px solid #2a6df4;border-radius:10px;padding:12px 24px;font-size:30px}
.obj b{color:#12284c}
.grid{display:grid;gap:20px;flex:1;min-height:0}
.panel{background:#fff;border:3px solid #c9d6ea;border-radius:14px;overflow:hidden;display:flex;flex-direction:column;min-height:0}
.panel>h2{background:#1b3a6b;color:#fff;font-size:34px;padding:8px 20px;font-weight:700}
.panel>.body{padding:14px 20px;display:flex;flex-direction:column;gap:10px;flex:1;min-height:0}
.panel.c1>h2{background:#6b3fa0}.panel.c2>h2{background:#1f6fd1}.panel.c3>h2{background:#0f8a8a}
.panel.c4>h2{background:#2b8a3e}.panel.c5>h2{background:#d9730d}.panel.c6>h2{background:#c2255c}
.panel.warn>h2{background:#b42318}
.flow{display:flex;align-items:stretch;gap:0}
.step{flex:1;border-radius:12px;padding:10px 12px;color:#fff;font-size:27px;line-height:1.2}
.step b{display:block;font-size:31px;margin-bottom:4px}
.step .n{display:inline-block;background:rgba(255,255,255,.28);border-radius:50%%;width:42px;height:42px;text-align:center;line-height:42px;margin-right:8px;font-weight:800}
.arr{flex:0 0 38px;display:flex;align-items:center;justify-content:center;font-size:44px;color:#12284c;font-weight:800}
.vflow{display:flex;flex-direction:column;gap:0}
.vflow .arr{flex:none;height:34px;transform:rotate(90deg);width:100%%;font-size:38px}
table{border-collapse:collapse;width:100%%;font-size:27px}
th{background:#dfe9f8;text-align:left;padding:7px 12px;border:2px solid #c0cfe6;font-size:27px}
td{padding:6px 12px;border:2px solid #d7e1f1;vertical-align:top}
tr:nth-child(even) td{background:#f4f8fe}
code,.t{font-family:'SF Mono',Menlo,Consolas,monospace}
.term{background:#0e1b2e;color:#d6f5e3;border-radius:10px;padding:12px 18px;font-family:'SF Mono',Menlo,monospace;font-size:26px;line-height:1.32;white-space:pre}
.term .c{color:#7e93b2}
.term .h{color:#ffd166}
ul{list-style:none;display:flex;flex-direction:column;gap:7px}
li{padding-left:26px;position:relative;font-size:28px}
li:before{content:'';position:absolute;left:4px;top:13px;width:11px;height:11px;border-radius:50%%;background:#2a6df4}
.take{background:#fff4e0;border:3px solid #f0a02e;border-radius:12px;padding:10px 22px;font-size:29px}
.take b.k{color:#b25e00;font-size:31px}
.note{background:#fff4e0;border-left:8px solid #f0a02e;padding:8px 14px;border-radius:8px;font-size:27px}
.bad{background:#fdecec;border-left:8px solid #d92d20;padding:8px 14px;border-radius:8px;font-size:27px}
.tagc{display:inline-block;background:#e6f0ff;border-radius:7px;padding:0 8px;font-family:Menlo,monospace;font-size:26px}
""" % (W, H)

def e(s): return html.escape(s, quote=False)
def md(s):
    """tiny inline markup: **bold**, `code`"""
    import re
    s = e(s)
    s = re.sub(r'`([^`]+)`', r'<span class="tagc">\1</span>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', s)
    return s

def panel(title, body, cls='', style=''):
    return f'<div class="panel {cls}" style="{style}"><h2>{md(title)}</h2><div class="body">{body}</div></div>'
def ul(items): return '<ul>' + ''.join(f'<li>{md(i)}</li>' for i in items) + '</ul>'
def table(head, rows):
    h = ''.join(f'<th>{md(c)}</th>' for c in head)
    r = ''.join('<tr>' + ''.join(f'<td>{md(c)}</td>' for c in row) + '</tr>' for row in rows)
    return f'<table><tr>{h}</tr>{r}</table>'
def term(text):
    out = []
    for line in text.strip('\n').split('\n'):
        if '#' in line and not line.strip().startswith('#'):
            a, b = line.split('#', 1); out.append(f'{e(a)}<span class="c">#{e(b)}</span>')
        elif line.strip().startswith('#'):
            out.append(f'<span class="c">{e(line)}</span>')
        else: out.append(e(line))
    return '<div class="term">' + '\n'.join(out) + '</div>'
def flow(steps, colors=None):
    palette = colors or ['#6b3fa0', '#1f6fd1', '#0f8a8a', '#2b8a3e', '#d9730d', '#c2255c', '#5c6bc0']
    parts = []
    for i, (t, d) in enumerate(steps):
        parts.append(f'<div class="step" style="background:{palette[i%len(palette)]}"><b><span class="n">{i+1}</span>{md(t)}</b>{md(d)}</div>')
        if i < len(steps)-1: parts.append('<div class="arr">&#10132;</div>')
    return '<div class="flow">' + ''.join(parts) + '</div>'
def vflow(steps, colors=None):
    palette = colors or ['#6b3fa0', '#1f6fd1', '#0f8a8a', '#2b8a3e', '#d9730d', '#c2255c', '#5c6bc0']
    parts = []
    for i, (t, d) in enumerate(steps):
        parts.append(f'<div class="step" style="background:{palette[i%len(palette)]}"><b><span class="n">{i+1}</span>{md(t)}</b>{md(d)}</div>')
        if i < len(steps)-1: parts.append('<div class="arr">&#10132;</div>')
    return '<div class="vflow">' + ''.join(parts) + '</div>'
def note(t): return f'<div class="note">{md(t)}</div>'
def bad(t): return f'<div class="bad">{md(t)}</div>'

def page(title, tag, objective, grid_css, cells, takeaways):
    tk = ' &nbsp;&bull;&nbsp; '.join(md(t) for t in takeaways)
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="page">
<div class="title"><h1>{e(title)}</h1><span class="tag">{e(tag)}</span></div>
<div class="obj"><b>You will understand:</b> {md(objective)}</div>
<div class="grid" style="{grid_css}">{''.join(cells)}</div>
<div class="take"><b class="k">Key takeaways:</b> {tk}</div>
</div></body></html>'''

def render(html_text, out_png, workdir='/tmp/ig'):
    os.makedirs(workdir, exist_ok=True)
    f = os.path.join(workdir, os.path.basename(out_png) + '.html')
    open(f, 'w').write(html_text)
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=1',
                    f'--screenshot={out_png}', f'--window-size={W},{H}', 'file://' + f],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_png
