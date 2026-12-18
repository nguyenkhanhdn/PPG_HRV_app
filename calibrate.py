"""Đối chiếu nhãn độc lập, không viết lại ngưỡng ứng dụng."""
import pandas as pd
import numpy as np
import sys
from pathlib import Path
data = pd.read_csv(sys.argv[1], dtype={'id':str})
for col in ('rest_RMSSD','rest_SDNN'):
    if col not in data: data[col]=np.nan
refs = pd.read_csv(sys.argv[2],dtype={'id':str})
if refs.empty or refs[['id','phase','usable','split','person']].isna().any().any():
    raise ValueError('Thiếu nhãn hoặc mã đối chiếu')
if not set(refs.phase)<=set(['rest','deep','stand']) or not set(refs.usable)<={0,1}:
    raise ValueError('Sai tên pha hoặc nhãn')
if refs.duplicated(['id','phase']).any() or data.id.duplicated().any():
    raise ValueError('Mã phiên hoặc nhãn bị trùng')
if set(refs.split)!={'dev','test'} or refs.groupby('person').split.nunique().max()>1:
    raise ValueError('Tách dev/test theo người, không dùng chung người')
rows=[]
for phase,g in refs.groupby('phase'):
    x=g.merge(data[['id',phase,'rest_RMSSD','rest_SDNN']].rename(columns={phase:'score'}),on='id',how='left',validate='one_to_one')
    if not x.score.between(0,1).all(): raise ValueError('Thiếu SQI phù hợp')
    def stats(part,t):
        y=part.usable.eq(1)
        if y.nunique()!=2: raise ValueError(f'{phase} cần đủ cả hai nhãn ở mỗi tập')
        ok=part.score.ge(t)
        return float(ok[y].mean()),float((~ok[~y]).mean())
    dev=x[x.split=='dev']
    test=x[x.split=='test']
    threshold=max(range(50,101),key=lambda k:(sum(stats(dev,k/100)),k))/100
    for label,t in [('current',.70),('previous',.90),('candidate',threshold)]:
        sens,spec=stats(test,t)
        row=dict(phase=phase,method=label,threshold=t,n_dev=len(dev),n_test=len(test),
                 sensitivity=sens,specificity=spec,balanced_accuracy=(sens+spec)/2)
        if phase=='rest':
            for metric in ('RMSSD','SDNN'):
                mask=test.score.ge(t)&test.usable.eq(1)
                err=(test.loc[mask,'rest_'+metric]-test.loc[mask,metric+'_ref']).abs().dropna()
                row[metric+'_pairs']=len(err)
                row[metric+'_MAE_ms']=err.mean()
        rows.append(row)
print(pd.DataFrame(rows).to_string(index=False))
pd.DataFrame(rows).to_csv('danh_gia_nguong.csv',index=False,encoding='utf-8-sig')
