import os,sys,json,copy,pandas as pd,time
sys.path.insert(0,'tools')
from ha import call
TZ='Australia/Sydney'
src=open('pyscript/appliance_detector.py').read()
A="\n# ==== ENGINE START ====\n"; B="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A)+len(A):src.index(B)],ns)
DEV=json.load(open('data/library.json'))['devices']
DEV['kettle']={'name':'Kettle','ph':'c','levels':[2240],'dmin':5,'dmed':160,'dmax':420}
a=pd.Timestamp(sys.argv[1],tz=TZ); ph=sys.argv[2]
e='sensor.phase_%s_unmetered'%ph
h=call({"type":"history/history_during_period","start_time":a.tz_convert('UTC').isoformat(),"entity_ids":[e],"minimal_response":True,"no_attributes":True})["result"][e]
s=pd.Series({pd.Timestamp(x.get('lu',x.get('lc')),unit='s',tz='UTC').tz_convert(TZ):pd.to_numeric(x['s'],errors='coerce') for x in h}).sort_index()
s=s[~s.index.duplicated(keep='last')].resample('5s').last().ffill().dropna()
lib=ns['Library'](copy.deepcopy(DEV)); P=ns['Phase'](ph,lib)
EV=[]
def onev(ev):
    pr,pu=lib.fingerprint_vote(ev['ph'],ev,True)
    alts=sorted([[round(v,2),k] for k,v in pr.items()],reverse=True)[:3]
    conf=pr.get(ev['dev'],0) if ev['dev'] else 0
    if ev['dev'] and conf>=0.8: lib.learn(ev,ev['dev'],'auto')
    EV.append((time.strftime('%H:%M:%S',time.localtime(ev['t0'])),ev['dev'],int(ev['dp']),int(ev['dur']),round(conf,2),alts,round(pu,2)))
lib.on_event=onev
if os.environ.get("SEED"):
    sys.path.insert(0,"nilm2"); from seed import SEED; lib.examples=list(SEED)
t0=time.time()
for t,x in s.items(): P.sample(t.timestamp(),float(x),t.hour)
print('secs',round(time.time()-t0,2))
for x in EV: print(x)
