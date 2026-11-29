# events Chris confirmed in conversation (29 Nov tests, kettle on C)
import time,datetime as D
def T(s): return D.datetime.strptime('2026-11-29 '+s,'%Y-%m-%d %H:%M:%S').timestamp()
SEED=[]
for st,dp,dur in [('12:37:40',1725,40),('12:42:30',1719,40),('12:44:05',1731,45),('12:45:50',1741,40),('12:47:30',1739,40),('12:49:10',1777,35),('12:50:50',1756,40),('12:52:30',1724,35),('12:54:10',1805,35),('12:57:30',1792,30),('13:01:30',1806,35),('13:04:50',1747,35)]:
    SEED.append({'dev':'toaster','ph':'b','dp':dp,'dq':None,'hour':12 if st<'13' else 13,'dur':dur,'src':'user','t':T(st)})
SEED.append({'dev':'toaster','ph':'b','dp':920,'dq':None,'hour':12,'dur':420,'src':'user','t':T('12:32:40')})
for st,dp,dur in [('13:02:16',1500,15),('13:13:15',1450,3),('13:13:34',550,3),('13:13:54',560,7),('13:16:59',1300,3)]:
    SEED.append({'dev':'microwave','ph':'b','dp':dp,'dq':None,'hour':13,'dur':dur,'src':'user','t':T(st)})
SEED.append({'dev':'kettle','ph':'c','dp':2181,'dq':None,'hour':18,'dur':170,'src':'user','t':T('08:26:00')-50000})
SEED.append({'dev':'kettle','ph':'c','dp':2302,'dq':None,'hour':8,'dur':150,'src':'user','t':T('08:26:00')})
