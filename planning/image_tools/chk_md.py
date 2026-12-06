"""Check python blocks in a chapter: REPL blocks via doctest; script blocks followed by a ```text block must print exactly that."""
import re,sys,io,doctest,contextlib,traceback
s=open(sys.argv[1]).read()
blocks=list(re.finditer(r'```(\w+)\n(.*?)```',s,re.S))
bad=0;n=0
for i,b in enumerate(blocks):
    lang,code=b[1],b[2]
    if lang!='python': continue
    if '>>>' in code:
        n+=1
        t=doctest.DocTestParser().get_doctest(code,{},'blk%d'%i,None,0)
        r=doctest.DocTestRunner(optionflags=doctest.ELLIPSIS|doctest.NORMALIZE_WHITESPACE)
        out=io.StringIO()
        r.run(t,out=out.write)
        if r.failures: bad+=1;print('REPL FAIL block',i,'\n',out.getvalue()[:800])
        continue
    nxt=blocks[i+1] if i+1<len(blocks) else None
    if nxt and nxt[1]=='text' and s[b.end():nxt.start()].strip()=='' and 'sys.argv' not in code and 'input(' not in code and 'Traceback' not in nxt[2]:
        n+=1
        buf=io.StringIO()
        try:
            with contextlib.redirect_stdout(buf): exec(compile(code,'blk%d'%i,'exec'),{'__name__':'__main__'})
        except Exception: buf.write('EXC '+traceback.format_exc()[-300:])
        if buf.getvalue().strip()!=nxt[2].strip():
            bad+=1;print('SCRIPT FAIL block',i,'\n--code--\n',code[:300],'\n--got--\n',buf.getvalue()[:400],'\n--want--\n',nxt[2][:400])
print('checked',n,'blocks; failures',bad)
