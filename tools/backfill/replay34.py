# Re-run Fri 27 00:00 -> now with the live detector (v34): per-phase from Sat 11:30, house-wide + Huawei phase vote before.
import sys,pickle,json,copy,pandas as pd
TZ='Australia/Sydney'
src=open('pyscript/appliance_detector.py').read()
A_="\n# ==== ENGINE START ====\n"; B_="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A_)+len(A_):src.index(B_)],ns)
L=json.load(open('data/library.json')); DEV=L['devices']; EX=L['examples']
A=pd.Timestamp('2026-11-27 00:00',tz=TZ); M=pd.Timestamp('2026-11-28 11:30',tz=TZ)
_,H_end,PHS=pickle.load(open('data/phases_live.pkl','rb'))
hours=pd.date_range(A,H_end,freq='h',inclusive='left')
acc={}
def add(t,k,p): h=t.floor('h'); acc[(h,k)]=acc.get((h,k),0)+p*5/3.6e6
# ---- part 1: house-wide with phase votes
METERED=['sensor.sonoff_1001e87340_power','sensor.sonoff_1001e87833_power','sensor.sonoff_1001e8783f_power','sensor.smart_plug_mini_power_2','sensor.smart_plug_mini_power','sensor.smart_plug_mini_power_3','sensor.fishpond_current_consumption','sensor.dryer_current_consumption','sensor.smart_plug_mini_power_6','sensor.smart_plug_mini_power_4','sensor.smart_plug_mini_power_5','sensor.smart_plug_mini_power_7','sensor.smart_plug_mini_power_8','sensor.smart_plug_mini_power_9','sensor.smart_plug_mini_power_10','sensor.tesla_power','sensor.chlorinator_pool_power','sensor.hot_water_power']
H='sensor.sigen_plant_consumed_power'
parts={}
for d in ['2026-11-27','2026-11-28']:
    o=pickle.load(open(f'data/day_{d}.pkl','rb'))
    for k,v in o.items(): parts.setdefault(k,[]).append(v)
O={k:pd.concat(v).sort_index().dropna().tz_convert(TZ) for k,v in parts.items()}
g=pd.date_range(A,M,freq='5s',inclusive='left')
def ff(s):
    s=s[~s.index.duplicated(keep='last')]; return s.reindex(s.index.union(g)).ffill().reindex(g)
tot=ff(O[H])*1000
for e in METERED:
    if e in O and len(O[e]): v=ff(O[e]).fillna(0); tot=tot-(v.abs() if 'hot_water' in e else v)
imp={p:-O[f'sensor.power_meter_phase_{p}_active_power'] for p in 'abc'}
imp={p:s[~s.index.duplicated(keep='last')] for p,s in imp.items()}
def vote(t,d):
    T=pd.Timestamp(t,unit='s',tz='UTC').tz_convert(TZ); r={}
    for p in 'abc':
        s=imp[p]; pre=s[(s.index<=T-pd.Timedelta(seconds=8))]
        post=s[(s.index>T+pd.Timedelta(seconds=3))&(s.index<T+pd.Timedelta(seconds=60))]
        if not len(pre) or not len(post): return None
        r[p]=float(post.iloc[0]-pre.iloc[-1])
    sg=1 if d>0 else -1
    s=sorted(r.items(),key=lambda x:-sg*x[1])
    if sg*s[0][1]>=0.3*abs(d) and sg*(s[0][1]-s[1][1])>=0.3*abs(d): return s[0][0]
    return None
HD={k:dict(v,ph='h',orig=v['ph']) for k,v in DEV.items()}
lib=ns['Library'](copy.deepcopy(HD)); lib.examples=[dict(e,ph='h') for e in EX]
class VP(ns['Phase']):
    def _ups(self,h,t,d):
        v=vote(t,d); full=self.lib.devices
        self.lib.devices={k:x for k,x in full.items() if x['orig']==v or k in h.on}
        try: return super()._ups(h,t,d)
        finally: self.lib.devices=full
P=VP('h',lib)
for t,x in tot.items():
    if x!=x: continue
    P.sample(t.timestamp(),float(x),t.hour)
    for k in P.on: add(t,k,P.on[k]['p'])
print('part 1 done',flush=True)
# ---- part 2: per phase, every reading (short pulses / garage door bursts) + 5 s ticks
lib2=ns['Library'](copy.deepcopy(DEV)); lib2.examples=copy.deepcopy(EX)
for ph in 'abc':
    Q=ns['Phase'](ph,lib2)
    s=PHS[ph].tz_convert(TZ); s=s[~s.index.duplicated(keep='last')].dropna(); s=s[s.index>=M]
    ts=[x.timestamp() for x in s.index]; vs=[float(v) for v in s.values]
    nt=ts[0]-(ts[0]%5)+5; cur=vs[0]; pu=None
    for t,x in zip(ts,vs):
        while nt<=t:
            T=pd.Timestamp(nt,unit='s',tz='UTC').tz_convert(TZ)
            if pu is not None and nt-pu['last']>12:
                pu,e=Q.pulse(pu,nt,cur); Q.hold=False
                if e and e[0]=='end': add(T,e[1],e[2]*e[3]/5.0)
            Q.sample(nt,cur,T.hour)
            for k in Q.on: add(T,k,Q.on[k]['p'])
            nt+=5
        cur=x
        pu,e=Q.pulse(pu,t,x)
        if e and e[0]=='end':
            add(pd.Timestamp(t,unit='s',tz='UTC').tz_convert(TZ),e[1],e[2]*e[3]/5.0)
            Q.buf=[x]*3; Q.level=x; Q.pend=None
    print('phase',ph,'done',flush=True)
devE=pd.DataFrame(0.0,index=hours,columns=list(DEV))
for (h,k),v in acc.items():
    if h in devE.index: devE.loc[h,k]+=v
pickle.dump(devE,open('data/replay34.pkl','wb'))
print(devE.groupby(devE.index.date).sum().round(3).T)
