"""Index visible Sheet codes, without copying test signals into patient measurements."""
import json
from collections import defaultdict
from flask import request
from .services import natural_key, CODE_RE
from .db import now_iso
from .sheet_display import annotate


def index_source(db, src, tz, aliases, blocked):
    from .gsheet import _measured_at,set_setting
    if not hasattr(src,'df'):
        return
    from .intake import RESERVED,resolve
    order={}
    current=set()
    for sid,group in src.df.groupby('session_id',sort=False):
        code=aliases.get(sid,{}).get('source',sid).upper()
        run=resolve(db,sid)
        current.add(run['code'].upper() if run else code)
        order[sid]=[int(group.index.min())+2,_measured_at(group,None,tz)]
    set_setting(db,'sheet_order',json.dumps(order))
    # Only restore an unoccupied original ID with two concordant stored links.
    evidence=defaultdict(set)
    for table in ('measurements','sheet_sessions'):
        for r in db.query(f'SELECT user_id,session_id FROM {table} WHERE user_id IS NOT NULL AND session_id IS NOT NULL'):
            evidence[r['user_id']].add(r['session_id'].upper())
    for u in db.query("""SELECT u.id,u.code,s.session_id FROM users u
            JOIN sheet_sessions s ON s.user_id=u.id JOIN measurements m ON s.measurement_id=m.id
            AND m.user_id=u.id AND m.session_id=s.session_id
            WHERE u.role='user' AND u.origin='gsheet' AND u.can_login=0 AND u.is_synthetic=0"""):
        sid=u['session_id']
        new=sid.upper()
        if (sid.startswith("HIST-") or RESERVED.fullmatch(sid) or sid not in order or sid in aliases or sid in blocked or not CODE_RE.fullmatch(new)
                or u['code'].strip().upper() in current or evidence[u['id']]!={new}
                or db.one('SELECT id FROM users WHERE upper(trim(code))=?',[new])):
            continue
        db.update('users',u['id'],{'code':new})
        db.execute('UPDATE sheet_sessions SET code=? WHERE session_id=?',[new,sid])
        db.insert('audit_log',dict(ts=now_iso(),actor='sync',action='restore_code',
                                   detail=f"#{u['id']} {u['code']} → {new}"))


def prepare(db,rows):
    from .gsheet import get_setting
    spec=annotate(db,rows)
    order=json.loads(get_setting(db,'sheet_order','{}'))
    for s in rows:
        line,stamp=order.get(s['session_id'],[0,None])
        if not s['on_sheet']:
            stamp=json.loads(s.get('sqi_report') or '{}').get('measured_at')
            line=-1
        s.update(line=line,stamp=stamp,rank=(stamp or '',line,s.get('first_seen_at') or '',s['session_id']),
                 sort_code=s['display_code'],sort_name=(s['person'] or s['sample'] or {}).get('full_name') or (s['sample'] or {}).get('name',''))
    rows.sort(key=lambda s:s['rank'],reverse=True)
    return spec


def by_code(db,history=False):
    rows=db.query("""SELECT s.*,m.features AS raw_features FROM sheet_sessions s
       LEFT JOIN measurements m ON m.id=s.measurement_id
       WHERE (s.on_sheet=1 OR (?=1 AND s.state IN ('simulation','rejected','retake','imported')
          AND (s.user_id IS NOT NULL OR s.demo_source IS NOT NULL)))
          AND s.state NOT IN ('ignored','invalid')""",[int(history)])
    prepare(db,rows)
    groups=defaultdict(list)
    for s in rows:
        code=s['display_code'].strip().upper()
        if s['user_id'] and (s['person'] or {}).get('id')!=s['user_id']:
            continue
        groups[code].append(s)
    return groups


def paginate(rows,patients=False):
    opts={'new':'Phiên mới nhất','old':'Phiên cũ nhất','code':'Mã A → Z','desc':'Mã Z → A','name':'Tên A → Z'}
    if patients: opts.update(count='Nhiều lượt nhất',number='Số người bệnh')
    key=request.args.get('sort','new')
    if key not in opts: key='new'
    size=request.args.get('size',25,type=int)
    if size not in (10,25,50,100): size=25
    if key in ('new','old'):
        rows.sort(key=lambda r:r['rank'],reverse=key=='new')
        if patients: rows.sort(key=lambda r:not r['latest'])
    elif key=='number': rows.sort(key=lambda r:r.get('patient_no') or 10**12)
    elif key=='count': rows.sort(key=lambda r:-r['total_runs'])
    else:
        rows.sort(key=lambda r:natural_key(r['sort_name'] or '') if key=='name' else natural_key(r['sort_code']),reverse=key=='desc')
    n=len(rows)
    pages=max(1,(n+size-1)//size)
    page=min(pages,max(1,request.args.get('page',1,type=int)))
    params={k:request.args[k] for k in ('q','loc','state','code') if k in request.args}
    start=(page-1)*size
    return rows[start:start+size],dict(options=opts,sort=key,size=size,page=page,pages=pages,n=n,params=params)
