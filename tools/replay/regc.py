import os,sys,json,copy,pickle,pandas as pd
src=open(sys.argv[1]).read()
A="\n# ==== ENGINE START ====\n"; B="\n# ==== ENGINE END ====\n"
ns={}; exec(src[src.index(A)+len(A):src.index(B)],ns)
DEV=json.load(open('data/library.json'))['devices']
data=pickle.load(open('data/data.pkl','rb'))
ph=sys.argv[2]
lib=ns['Library'](copy.deepcopy(DEV)); Q=ns['Phase'](ph,lib); U=[]
for i,t in enumerate(data[ph].index):
    Q.sample(t.timestamp(),float(data[ph].iloc[i]),t.hour)
    for u in Q.unknown: pass
    if Q.unknown and (i%120==0): U.append((t.strftime('%a %H:%M'),[int(u['p']) for u in Q.unknown],int(Q.base),int(data[ph].iloc[i])))
for x in U[:40]: print(x)
