import sys,pickle,json,copy,pandas as pd
TZ='Australia/Sydney'
src=open('pyscript/appliance_detector.py').read()
A_="\n# ==== ENGINE START ====\n"; B_="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A_)+len(A_):src.index(B_)],ns)
L=json.load(open('data/library.json')); DEV=L['devices']
_,H_end,PHS=pickle.load(open('data/phases_live.pkl','rb'))
s=PHS['a'].tz_convert(TZ); s=s[~s.index.duplicated(keep='last')].dropna()
lib=ns['Library'](copy.deepcopy(DEV)); lib.examples=copy.deepcopy(L['examples']); P=ns['Phase']('a',lib)
pu=None; ts=[x.timestamp() for x in s.index]; vs=list(s.values); nt=ts[0]; cur=vs[0]
for t,x in zip(ts,vs):
    while nt<=t:
        P.sample(nt,cur,pd.Timestamp(nt,unit='s',tz='UTC').tz_convert(TZ).hour); nt+=5
    cur=x
    pu,e=P.pulse(pu,t,x)
    if e and e[0]=='end': P.buf=[x]*3; P.level=x; P.pend=None
for n in P.log: print(pd.Timestamp(n[0],unit='s',tz='UTC').tz_convert(TZ).strftime('%a %H:%M:%S'),n[1])
