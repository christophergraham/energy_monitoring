import sys,pickle,pandas as pd;sys.path.insert(0,'tools')
from ha import call
TZ='Australia/Sydney'
a=pd.Timestamp('2026-11-28 11:30',tz=TZ); b=pd.Timestamp.now(tz=TZ).floor('h')
out={}
for ph in 'abc':
    ids=[f'sensor.phase_{ph}_untracked',f'sensor.phase_{ph}_unmetered']
    ser={}
    t=a
    while t<b:
        t2=min(t+pd.Timedelta(hours=8),b)
        h=call({"type":"history/history_during_period","start_time":t.tz_convert('UTC').isoformat(),"end_time":t2.tz_convert('UTC').isoformat(),"entity_ids":ids,"minimal_response":True,"no_attributes":True})["result"]
        for e in ids:
            ser.setdefault(e,[]).extend((pd.Timestamp(x.get('lu',x.get('lc')),unit='s',tz='UTC'),pd.to_numeric(x['s'],errors='coerce')) for x in h.get(e,[]))
        t=t2
    S={}
    for e,v in ser.items():
        s=pd.Series(dict(v)).sort_index(); S[e]=s[~s.index.duplicated(keep='last')].dropna()
    um=S[ids[1]]; ut=S[ids[0]]
    first=um.index[0] if len(um) else b.tz_convert('UTC')
    s=pd.concat([ut[ut.index<first],um]).sort_index()
    out[ph]=s
    print(ph,len(s),first)
pickle.dump((a,b,out),open('data/phases_live.pkl','wb'))
