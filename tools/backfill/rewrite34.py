import sys,pickle,json,pandas as pd;sys.path.insert(0,'tools')
from ha import call
DRY=sys.argv[1]=='dry'
TZ='Australia/Sydney'
DEV=json.load(open('data/library.json'))['devices']
E=pickle.load(open('data/replay34.pkl','rb'))
_,H_end,_=pickle.load(open('data/phases_live.pkl','rb'))
A=pd.Timestamp('2026-11-27 00:00',tz=TZ)
hours=pd.date_range(A,H_end,freq='h',inclusive='left'); E=E.reindex(hours).fillna(0)
PLUGS={'a':['sensor.sonoff_1001e87340_energy_day','sensor.sonoff_1001e8783f_energy_day','sensor.serverroom_today_s_consumption','sensor.smart_plug_mini_energy_4','sensor.smart_plug_mini_energy_8','sensor.tesla_energy','sensor.chlorinator_pool_energy','sensor.smart_plug_mini_energy_2'],
 'b':['sensor.smart_plug_mini_energy','sensor.smart_plug_mini_energy_3','sensor.dryer_today_s_consumption','sensor.smart_plug_mini_energy_5','sensor.smart_plug_mini_energy_7','sensor.smart_plug_mini_energy_9'],
 'c':['sensor.sonoff_1001e87833_energy_day','sensor.smart_plug_mini_energy_6','sensor.smart_plug_mini_energy_10','sensor.hot_water_energy']}
ids=[f'sensor.{k}_energy' for k in DEV]+[f'sensor.phase_{p}_{x}_energy' for p in 'abc' for x in ('load','untracked')]+sum(PLUGS.values(),[])
r=call({"type":"recorder/statistics_during_period","start_time":A.tz_convert('UTC').isoformat(),"end_time":H_end.tz_convert('UTC').isoformat(),"statistic_ids":ids,"period":"hour","types":["sum","state","change"]})["result"]
st={k:{pd.Timestamp(x['start'],unit='ms',tz='UTC').tz_convert(TZ):x for x in v} for k,v in r.items()}
meta=lambda i:{"has_mean":False,"mean_type":0,"has_sum":True,"name":None,"source":"recorder","statistic_id":i,"unit_of_measurement":"kWh","unit_class":"energy"}
def write(i,ser,label):
    rows=st.get(i,{})
    # keep everything before A as is: start from the sum just before A
    before=0.0
    old_last=rows[max(rows)]['sum'] if rows else 0.0
    prev=[x for h,x in rows.items() if h<A]
    if prev: before=prev[-1]['sum']
    cum=ser.cumsum()+before; new_last=float(cum.iloc[-1])
    out=[{"start":h.tz_convert('UTC').isoformat(),"state":(rows[h]['state'] if h in rows and rows[h].get('state') is not None else 0.0),"sum":float(c)} for h,c in cum.items()]
    old=pd.Series({h:(rows[h].get('change') or 0.0) for h in hours if h in rows})
    print(f'{label:22} old {old.groupby(old.index.date).sum().round(2).tolist() if len(old) else "-"}  new {ser.groupby(ser.index.date).sum().round(2).tolist()}')
    if DRY: return
    call({"type":"recorder/import_statistics","metadata":meta(i),"stats":out})
    d=new_last-old_last
    if abs(d)>0.0005:
        call({"type":"recorder/adjust_sum_statistics","statistic_id":i,"start_time":H_end.tz_convert('UTC').isoformat(),"adjustment":d,"adjustment_unit_of_measurement":"kWh"})
for k in DEV:
    if k=='coffee_machine':
        # its short pulses need the fast readings the replay doesn't have: keep what was recorded live
        rows=st.get('sensor.coffee_machine_energy',{})
        E[k]=pd.Series({h:max(0.0,(rows[h].get('change') or 0.0)) if h in rows else 0.0 for h in hours})
        continue
    write(f'sensor.{k}_energy',E[k],k)
for p in 'abc':
    lrows=st.get(f'sensor.phase_{p}_load_energy',{})
    load=pd.Series({h:max(0.0,(lrows[h].get('change') or 0.0)) if h in lrows else 0.0 for h in hours})
    plug=pd.Series(0.0,index=hours)
    for i in PLUGS[p]:
        for h,x in st.get(i,{}).items():
            if h in plug.index: plug[h]+=max(0.0,x.get('change') or 0.0)
    devp=E[[k for k in DEV if DEV[k]['ph']==p]].sum(axis=1)
    unt=(load-plug-devp).clip(lower=0)
    print(f'   phase {p}: load {load.sum():.2f} plugs {plug.sum():.2f} devices {devp.sum():.2f} untracked {unt.sum():.2f}  (hours missing load: {(~load.index.isin(list(lrows))).sum()})')
    write(f'sensor.phase_{p}_untracked_energy',unt,f'phase_{p}_untracked')
