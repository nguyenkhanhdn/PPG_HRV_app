import sys, pandas as pd, numpy as np
from ml import session,ppg_sim as p
from pathlib import Path
df=pd.read_csv(sys.argv[1],sep=None,engine='python')
out=[]
for sid,g in df.groupby('session_id'):
 s=session.prepare(g)
 if s['fs']!=10 or len(s['x'])!=4200 or len(g)!=4200: raise ValueError(f'{sid} cần 4200 mẫu ở 10 Hz')
 x=s['x']
 def run(x):
  return p.process_lowrate_robust(x,10,t_db=s['t_db'],t_st=s['t_st'],bad=s['bad'],missing=s['missing'])
 f,info=session.analyze(g)
 raw=g[session.amplitude_column(g)].to_numpy(float)
 row=dict(so_pha_dat_070=info['technical']['count'],dat_ky_thuat=info['technical']['complete'],id=sid,rows=len(g),timing_errors=int((g.t_ms.to_numpy()!=np.arange(len(g))*100).sum()),jump1000=int(sum(abs(np.diff(raw))>1000)),sat=info['device_fix']['saturated'],masked=info['device_fix']['masked'],inverted=info['inverted'],SQI=f['SQI'],opposite=run(-x)['SQI'])
 for k in ['match_before','match_after','penalized','candidates','n_beats','rejected_pct','glitch_pct','n_nn','RMSSD','SDNN','EI_diff','EI_ratio','r30_15']:
  row[k]=f.get(k)
 for name,q in info['phases'].items():
  row[name]=q['sqi']
  for key in ('status','match','amplitude_pct','usable_pct','missing_pct','beats'):
   row[name+'_'+key]=q[key]
  for key,value in q['metrics'].items():
   row[name+'_'+key]=value
 out.append(row)
print(pd.DataFrame(out).round(3).to_string(index=False))
pd.DataFrame(out).to_csv('doi_chieu_pha.csv',index=False,encoding='utf-8-sig')
