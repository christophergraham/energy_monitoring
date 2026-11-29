import sys,pickle,os,time,pandas as pd;sys.path.insert(0,'tools')
from ha import call
TZ='Australia/Sydney'
PLUGS=['sensor.sonoff_1001e87340_power','sensor.sonoff_1001e87833_power','sensor.sonoff_1001e8783f_power','sensor.smart_plug_mini_power_2','sensor.smart_plug_mini_power','sensor.smart_plug_mini_power_3','sensor.fishpond_current_consumption','sensor.dryer_current_consumption','sensor.smart_plug_mini_power_6','sensor.smart_plug_mini_power_4','sensor.smart_plug_mini_power_5','sensor.smart_plug_mini_power_7','sensor.smart_plug_mini_power_8','sensor.smart_plug_mini_power_9','sensor.smart_plug_mini_power_10','sensor.tesla_power','sensor.chlorinator_pool_power','sensor.hot_water_power']
PH=['sensor.power_meter_phase_a_active_power','sensor.power_meter_phase_b_active_power','sensor.power_meter_phase_c_active_power']
H='sensor.sigen_plant_consumed_power'
def get(day):
    f=f'data/day_{day}.pkl'
    if os.path.exists(f): return
    a=pd.Timestamp(day,tz=TZ); b=a+pd.Timedelta(days=1)
    t=time.time()
    r=call({"type":"history/history_during_period","start_time":a.tz_convert('UTC').isoformat(),"end_time":b.tz_convert('UTC').isoformat(),"entity_ids":[H]+PH+PLUGS,"minimal_response":True,"no_attributes":True})["result"]
    out={}
    for e,v in r.items():
        s=pd.Series({pd.Timestamp(x.get('lu',x.get('lc')),unit='s',tz='UTC'):pd.to_numeric(x['s'],errors='coerce') for x in v},dtype=float).sort_index()
        out[e]=s[~s.index.duplicated(keep='last')]
    pickle.dump(out,open(f,'wb'))
    print(day,len(out),{k[7:20]:len(v) for k,v in out.items() if k in [H]+PH},round(time.time()-t,1),'s',flush=True)
for d in sys.argv[1:]: get(d)
