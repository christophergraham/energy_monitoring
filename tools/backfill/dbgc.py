import sys,pickle,json,copy,pandas as pd
TZ='Australia/Sydney'
src=open('pyscript/appliance_detector.py').read()
A_="\n# ==== ENGINE START ====\n"; B_="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A_)+len(A_):src.index(B_)],ns)
L=json.load(open('data/library.json')); DEV=L['devices']
_,H_end,PHS=pickle.load(open('data/phases_live.pkl','rb'))
ph=sys.argv[1]; a=pd.Timestamp(sys.argv[2],tz=TZ); b=pd.Timestamp(sys.argv[3],tz=TZ)
grid=pd.date_range(a,b,freq='5s')
s=PHS[ph].tz_convert(TZ); s=s[~s.index.duplicated(keep='last')]; v=s.reindex(s.index.union(grid)).ffill().reindex(grid)
lib=ns['Library'](copy.deepcopy(DEV)); lib.examples=copy.deepcopy(L['examples']); P=ns['Phase'](ph,lib)
for t,x in v.items(): P.sample(t.timestamp(),float(x),t.hour)
for n in P.log: print(pd.Timestamp(n[0],unit='s',tz='UTC').tz_convert(TZ).strftime('%a %H:%M:%S'),n[1])
