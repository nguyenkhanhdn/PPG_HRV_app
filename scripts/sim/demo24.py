"""Generate separate test sessions with no input from patients. Run python -m scripts.sim.demo24."""
from .gen3 import CASES,make
from ml.session import analyze
import pandas as pd
import numpy as np
from pathlib import Path

def main():
    out = Path(__file__).resolve().parents[2]/'data'
    sessions, scores = [], []
    for i in range(1,25):
        _,_,params,si,h = CASES[(i-1)%3]
        sid = f'SIM-SQI-{i:02d}'
        g = make(sid,dict(params,hr=params['hr']+i%7-3),si,h,20261214+i)
        # Simulate gradual amplitude changes and varying gain between phases.
        t=g.t_ms.to_numpy()/1000
        x=g.amplitude_AU.to_numpy()-50000
        ratio=[1.,.9,.8,.75,.65,.55][i%6]
        gain=np.where(t<300,1.,np.where(t<360,ratio,1.12))
        g['amplitude_AU']=np.rint(50000+x*gain*(1+.10*np.sin(.5*t))).astype(int)
        f,info=analyze(g)
        row=dict(session_id=sid,SQI=f['SQI'],**{k:v['sqi'] for k,v in info['phases'].items()})
        print(row,flush=True)
        scores.append(row)
        sessions.append(g)
    df=pd.DataFrame(scores)
    assert df.iloc[:,1:].min().min()>.75
    pd.concat(sessions).to_csv(out/'PPG_SIM_24.csv',index=False)
    df.to_csv(out/'SQI_SIM_24.csv',index=False)
if __name__=='__main__':
    main()
