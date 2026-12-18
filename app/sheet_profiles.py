"""Only parsed Sheet values may enter users. Suggestions are read-only."""
import csv, json, hashlib
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from .services import parse_profile_form, ValidationError, PROFILE_FIELDS, reanalyze_user

ALIASES = {
 'age': ('age','tuổi','tuoi'), 'birth_year': ('birth_year','năm sinh','nam_sinh'),
 'male': ('male','sex','gender','giới tính','gioi_tinh','giới'),
 'height_cm': ('height_cm','chiều cao','chiều cao (cm)','chieu_cao'),
 'weight_kg': ('weight_kg','cân nặng','cân nặng (kg)','can_nang'),
 'sbp': ('sbp','huyết áp tâm thu','ha_tam_thu'),
 'dm': ('dm','diabetes','đái tháo đường'), 'htn': ('htn','hypertension','tăng huyết áp')}
def extract(df):
    cols = {str(c).lower().strip():c for c in df}
    chosen = [(k,cols[a]) for k,opts in ALIASES.items() for a in opts if a in cols]
    out = {}
    for code,g in df.groupby(df.session_id.str.upper(),sort=False):
        values = {}
        for k,c in chosen:
            for raw in g[c].dropna().unique():
                v=str(raw).strip().lower().replace(',','.')
                if not v: continue
                dest='birth_year' if k=='age' else k
                try:
                    if k in ('male','dm','htn'):
                        words={'nam':'1','nữ':'0','nu':'0','male':'1','female':'0'} if k=='male' else {'có':'1','không':'0','yes':'1','no':'0'}
                        v=words.get(v,v)
                        if v not in ('1','0','1.0','0.0'): raise ValueError
                        v=v[0]
                    if k in ('age','birth_year') and not float(v).is_integer(): raise ValueError
                    x=parse_profile_form({k:v})[dest]
                except (ValidationError,ValueError,OverflowError):
                    x=None
                values.setdefault(dest,set()).add(x)
        out[code]={k:next(iter(v)) if len(v)==1 else None for k,v in values.items()}
    return out

def snapshot(db):
    from .gsheet import get_setting
    return json.loads(get_setting(db,'profile_snapshot','{}'))

def sync_fields(db,u,fields):
    from .gsheet import get_setting,set_setting
    key='sheet_owned_'+str(u['id'])+'_'+u['code']
    owned=json.loads(get_setting(db,key,'{}'))
    update={k:v for k,v in fields.items() if v is not None and v!=u[k] and
            (u[k] is None or u[k]==owned.get(k))}
    if update:
        db.update('users',u['id'],update)
        u.update(update)
        owned.update(update)
        set_setting(db,key,json.dumps(owned))
        reanalyze_user(db,u)

@lru_cache(maxsize=1)
def defaults():
    with (Path(__file__).resolve().parents[1]/'data'/'Ho_so_mau_Sheet.csv').open(encoding='utf-8-sig') as f:
        return {p['code']:p for p in csv.DictReader(f)}

def card(code,fields,u=None):
    code=code.upper()
    u=u or {}
    bank=defaults()
    p=bank.get(code) or list(bank.values())[int(hashlib.sha256(code.encode()).hexdigest(),16)%len(bank)]
    year=datetime.now().year
    suggested=dict(birth_year=year-int(p['age']),male=int(p['sex']=='Nam'),height_cm=int(p['height_cm']),
                   weight_kg=float(p['weight_kg']),sbp=int(p['sbp']),dm=int(p['diabetes']=='Có'),htn=int(p['hypertension']=='Có'))
    values={}
    auto=[]
    conflict=[]
    for k in PROFILE_FIELDS:
        v=u.get(k)
        if k in fields:
            if fields[k] is None or (v is not None and fields[k]!=v):
                conflict.append(PROFILE_FIELDS[k])
            elif v is None: v=fields[k]
        if v is None and k not in fields:
            v=suggested[k]
            auto.append(k)
        values[k]=v
    def show(k,transform=str):
        return '—' if values[k] is None else transform(values[k])+(' *' if k in auto else '')
    def flag(v): return 'Có' if v else 'Không'
    h,w=values['height_cm'],values['weight_kg']
    bmi=(f'{w/(h/100)**2:.1f}'+(' *' if 'height_cm' in auto or 'weight_kg' in auto else '')) if h and w else '—'
    return dict(name=u.get('full_name') or (p['name'] if code in bank else code),code=code,
                age=show('birth_year',lambda v:str(year-v)),sex=show('male',lambda v:'Nam' if v else 'Nữ'),
                height_cm=show('height_cm'),weight_kg=show('weight_kg'),bmi=bmi,sbp=show('sbp'),
                diabetes=show('dm',flag),hypertension=show('htn',flag), conflict=', '.join(conflict),auto=auto)
