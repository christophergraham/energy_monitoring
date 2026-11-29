# Fri 27 00:00 -> Sat 28 11:00: whole-house 5 s reading, each step's phase voted from the Huawei per-phase meter,
# devices only matched on their own phase (unsure phase = left as unknown)
import sys,pickle,json,copy,pandas as pd,numpy as np
TZ='Australia/Sydney'
src=open('pyscript/appliance_detector.py').read()
eng=src.split("# ==== ENGINE START ====")[1].split("# ==== ENGINE END ====")[0]; ns={}; exec(eng,ns)
DEV=json.load(open('data/devices.json'))
A=pd.Timestamp('2026-11-27 00:00',tz=TZ); B=pd.Timestamp('2026-11-28 11:30',tz=TZ)
METERED=['sensor.sonoff_1001e87340_power','sensor.sonoff_1001e87833_power','sensor.sonoff_1001e8783f_power','sensor.smart_plug_mini_power_2','sensor.smart_plug_mini_power','sensor.smart_plug_mini_power_3','sensor.fishpond_current_consumption','sensor.dryer_current_consumption','sensor.smart_plug_mini_power_6','sensor.smart_plug_mini_power_4','sensor.smart_plug_mini_power_5','sensor.smart_plug_mini_power_7','sensor.smart_plug_mini_power_8','sensor.smart_plug_mini_power_9','sensor.smart_plug_mini_power_10','sensor.tesla_power','sensor.chlorinator_pool_power','sensor.hot_water_power']
H='sensor.sigen_plant_consumed_power'
parts={}
for d in ['2026-11-27','2026-11-28']:
    o=pickle.load(open(f'data/day_{d}.pkl','rb'))
    for k,v in o.items(): parts.setdefault(k,[]).append(v)
O={k:pd.concat(v).sort_index().dropna().tz_convert(TZ) for k,v in parts.items()}
g=pd.date_range(A,B,freq='5s',inclusive='left')
ff=lambda s: s[~s.index.duplicated(keep='last')].reindex(s.index[~s.index.duplicated(keep='last')].union(g)).ffill().reindex(g)
hs=ff(O[H])*1000; tot=hs.copy()
for e in METERED:
    if e in O and len(O[e]): v=ff(O[e]).fillna(0); tot=tot-(v.abs() if 'hot_water' in e else v)
imp={p:-O[f'sensor.power_meter_phase_{p}_active_power'] for p in 'abc'}
imp={p:s[~s.index.duplicated(keep='last')] for p,s in imp.items()}
# phase load (Wh per hour) from house + Huawei per-phase
I={p:ff(imp[p]) for p in 'abc'}; sI=I['a']+I['b']+I['c']
pload={p:((I[p]+(hs-sI)/3).clip(lower=0)*5/3.6e6).groupby(g.floor('h')).sum() for p in 'abc'}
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
class Lib(ns['Library']):
    def matching(self,ph,d,exclude):
        v=vote(self.tnow,d)
        if v is None: return []
        out=[]
        for k in self.devices:
            dv=self.devices[k]
            if dv['ph']!=v or k in exclude: continue
            be=None
            for lv in dv['levels']:
                err=abs(d-lv)
                if err<=ns['tol'](lv) and (be is None or err/lv<be): be=err/lv
            if be is not None: out.append([be,dv['dmed'],k])
        return out
devs={k:dict(v,ph=v['ph']) for k,v in DEV.items()}
lib=Lib(devs); P=ns['Phase']('h',lib)
# engine's level checks use self.devices[k] regardless of phase; matching uses votes
acc={}
for t,x in tot.items():
    if x!=x: continue
    lib.tnow=t.timestamp()
    P.sample(t.timestamp(),float(x),t.hour)
    for k in P.on:
        h=t.floor('h'); acc[(h,k)]=acc.get((h,k),0)+P.on[k]['p']*5/3.6e6
devE=pd.DataFrame(0.0,index=pd.date_range(A,B,freq='h',inclusive='left'),columns=list(DEV))
for (h,k),v in acc.items(): devE.loc[h,k]+=v
pickle.dump((devE,pd.DataFrame(pload)),open('data/pre2.pkl','wb'))
print(devE.groupby(devE.index.date).sum().round(3).T)
print(pd.DataFrame(pload).groupby(pd.DataFrame(pload).index.date).sum().round(2))
