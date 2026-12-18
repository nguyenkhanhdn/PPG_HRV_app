"""Phân tách theo lần chạy đồng hồ trước khi gom mã. Không sửa dữ liệu nguồn."""
from functools import lru_cache
from pathlib import Path
from hashlib import sha256
import numpy as np
import pandas as pd
from ml.session import amplitude_column


def waveform(g):
    a = pd.to_numeric(g[amplitude_column(g)], errors='coerce')
    return sha256(np.asarray(a, dtype='<f8').tobytes()).hexdigest()


def digest(g):
    cols = ['t_ms',amplitude_column(g)] + (['phase'] if 'phase' in g else [])
    return sha256(pd.util.hash_pandas_object(g[cols], index=False).values.tobytes()).hexdigest()


@lru_cache(maxsize=1)
def library():
    d = pd.read_csv(Path(__file__).resolve().parents[1]/'data'/'PPG_SIM_24.csv')
    return {waveform(g):sid for sid,g in d.groupby('session_id')}


def split(df):
    d = df.reset_index(drop=True).copy()
    reserved = set(d.session_id.str.upper())
    aliases, blocked, used = {}, {}, set()
    for sid, group in d.groupby('session_id', sort=False):
        # Chỉ tách khi đồng hồ bắt đầu lại từ 0. Không sắp xếp trước bước này.
        blocks = group.groupby(group.t_ms.eq(0).cumsum(), sort=False)
        real = []
        for _, g in blocks:
            match = library().get(waveform(g)) if len(g)==4200 else None
            if not match and not str(sid).upper().startswith('SIM-SQI-'):
                real.append(g)
                continue
            canonical = match or sid
            key = canonical
            n = 1
            while key.upper() in used or (key.upper() in reserved and key != sid):
                n += 1
                key = f'{canonical[:50]}-B{n}'
            used.add(key.upper())
            aliases[key] = dict(source=sid, example=match, start=int(g.index.min())+2,
                                end=int(g.index.max())+2)
            d.loc[g.index,'session_id'] = key
        if len(real)>1 or any(g.t_ms.duplicated().any() for g in real):
            blocked[sid] = 'Có nhiều bản ghi cùng mốc thời gian. Cần tách lượt đo trước khi phân tích.'
    # Nếu hai mã chỉ khác kiểu viết, không âm thầm ghép hồ sơ.
    ids = d.session_id.drop_duplicates()
    for key in ids[ids.str.upper().duplicated(keep=False)]:
        blocked[key] = 'Trùng mã khi chuẩn hóa chữ hoa. Cần kiểm tra mã trên Sheet.'
    return d, aliases, blocked


def legacy_blocks(d,aliases,blocked,known):
    """Only accept a complete, time-ordered 10 Hz run. Keep first legacy key."""
    import re
    mapping=dict(known)
    originals=set(d.session_id.str.upper())
    for sid,g in d.groupby('session_id',sort=False):
        if sid in aliases or sid.upper().startswith(('DO-','HIST-','SIM-')): continue
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,60}',sid): continue
        if blocked.get(sid,'').startswith('Trùng mã'): continue
        parts=[x for _,x in g.groupby(g.t_ms.eq(0).cumsum(),sort=False)]
        if len(parts)==1 and sid not in known.values(): continue
        if not all(len(x)==4200 and np.array_equal(x.t_ms.to_numpy(),np.arange(4200)*100)
                   and 'phase' in x and x.phase.nunique()==3 for x in parts): continue
        keys=['HIST-'+sha256((sid+'|'+waveform(x)).encode()).hexdigest()[:24].upper() for x in parts]
        if len(set(keys))!=len(keys) or originals.intersection(keys):
            blocked[sid]='Có bản ghi trùng. Cần đối chiếu trước khi phân tích.'
            continue
        blocked.pop(sid,None)
        for i,(key,x) in enumerate(zip(keys,parts)):
            if i==0 and key not in known: continue
            mapping[key]=sid
            d.loc[x.index,'session_id']=key
    return mapping
