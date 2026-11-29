import os,sys,json,copy,pickle,pandas as pd
sys.path.insert(0,'tools')
from ha import call
TZ='Australia/Sydney'
src=open(sys.argv[1]).read()
A="\n# ==== ENGINE START ====\n"; B="\n# ==== ENGINE END ====\n"
eng=src[src.index(A)+len(A):src.index(B)]; ns={}; exec(eng,ns)
DEV=json.load(open(os.environ.get('LIB','data/devices.json')))
DEV=DEV.get('devices',DEV)
if 'devices' not in DEV and 0: pass
DEV['toaster']['name']='Toaster & air fryer'; DEV['toaster']['group']=True; DEV['toaster']['dmax']=3600; DEV['toaster']['dmed']=300
a=pd.Timestamp(sys.argv[2],tz=TZ)
h=call({"type":"history/history_during_period","start_time":a.tz_convert('UTC').isoformat(),"entity_ids":['sensor.phase_b_unmetered'],"minimal_response":True,"no_attributes":True})["result"]['sensor.phase_b_unmetered']
s=pd.Series({pd.Timestamp(x.get('lu',x.get('lc')),unit='s',tz='UTC').tz_convert(TZ):pd.to_numeric(x['s'],errors='coerce') for x in h}).sort_index()
s=s[~s.index.duplicated(keep='last')].resample(os.environ.get('RS','5s')).last().ffill().dropna()
lib=ns['Library'](copy.deepcopy(DEV)); P=ns['Phase']('b',lib)
import time; t0=time.time()
for t,x in s.items(): P.sample(t.timestamp(),float(x),t.hour)
s.to_csv('data/last.csv'); print('secs',round(time.time()-t0,2),'samples',len(s))
for e in P.log: print(pd.Timestamp(e[0],unit='s',tz='UTC').tz_convert(TZ).strftime('%H:%M:%S'),e[1])
print('on',{k:int(v['p']) for k,v in P.on.items()},'unknown',[int(u['p']) for u in P.unknown],'base',int(P.base),'last',s.index[-1].strftime('%H:%M:%S'),int(s.iloc[-1]))
if len(sys.argv)>3:
    data=pickle.load(open('data/data.pkl','rb'))
    lib=ns['Library'](copy.deepcopy(DEV)); Q={ph:ns['Phase'](ph,lib) for ph in 'abc'}; E={}; U={p:0 for p in 'abc'}
    t0=time.time()
    for i,t in enumerate(data['a'].index):
        for ph in 'abc':
            Q[ph].sample(t.timestamp(),float(data[ph].iloc[i]),t.hour)
            for k in Q[ph].on: E[k]=E.get(k,0)+Q[ph].on[k]['p']*5/3.6e6
            for u in Q[ph].unknown: U[ph]+=u['p']*5/3.6e6
    print('regression secs',round(time.time()-t0,1),{k:round(v,3) for k,v in E.items()},'unknown kWh',{k:round(v,2) for k,v in U.items()})
    print('candidates',{c:(x['n'],med) for c,x in lib.cands.items() for med in [ns['med'](x['ps'])] if x['n']>=3})
