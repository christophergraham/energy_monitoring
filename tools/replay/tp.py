import os,sys,json,copy,pandas as pd
sys.path.insert(0,'tools')
from ha import call
TZ='Australia/Sydney'
src=open(sys.argv[1]).read()
A="\n# ==== ENGINE START ====\n"; B="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A)+len(A):src.index(B)],ns)
DEV=json.load(open('data/library.json'))['devices']
a=pd.Timestamp(sys.argv[2],tz=TZ); ph=sys.argv[3] if len(sys.argv)>3 else 'b'
e='sensor.phase_%s_unmetered'%ph
h=call({"type":"history/history_during_period","start_time":a.tz_convert('UTC').isoformat(),"entity_ids":[e],"minimal_response":True,"no_attributes":True})["result"][e]
ev=[]
for x in h:
    try: ev.append((float(x.get('lu',x.get('lc'))),float(x['s'])))
    except: pass
lib=ns['Library'](copy.deepcopy(DEV)); P=ns['Phase'](ph,lib)
pu=None; nt=ev[0][0]; cur=ev[0][1]; out=[]
for t,x in ev:
    while nt<=t:
        P.sample(nt,cur,13); nt+=5
    cur=x
    pu,e2=P.pulse(pu,t,x)
    if e2 and e2[0]!='show': out.append((pd.Timestamp(t,unit='s',tz='UTC').tz_convert(TZ).strftime('%H:%M:%S'),e2))
    if e2 and e2[0]=='end': P.buf=[x]*3; P.level=x; P.pend=None

for o in out: print(o)
for n in P.log: print(pd.Timestamp(n[0],unit='s',tz='UTC').tz_convert(TZ).strftime('%H:%M:%S'),n[1])
