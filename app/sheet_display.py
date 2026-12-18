import csv
import json
import math
from pathlib import Path
from . import reference


def pulse(features):
    nn = features.get('meanNN')
    if nn and math.isfinite(nn) and nn > 0:
        return 60000 / nn


def annotate(db, rows):
    from .sheet_profiles import snapshot,card
    source_fields=snapshot(db)
    spec = reference.current(db)['HR']
    profiles = {x['code'].upper():x for x in db.query(
        "SELECT id,code,full_name,birth_year,male,height_cm,weight_kg,sbp,dm,htn FROM users WHERE role='user' AND code IS NOT NULL")}
    linked={r['sid']:r['code'] for r in db.query('SELECT r.sid,u.code FROM intake_runs r JOIN users u ON u.id=r.user_id')}
    from .gsheet import get_setting
    linked.update(json.loads(get_setting(db,'history_keys','{}')))
    for s in rows:
        source = json.loads(s.get('demo_source') or '{}')
        code = source.get('source') or linked.get(s['session_id']) or s['session_id']
        s['display_code'] = code
        s['person'] = profiles.get(code.upper())
        s['sample'] = card(code,source_fields.get(code.upper(),{}),s["person"]) if s['on_sheet'] else None
        report = json.loads(s.get('sqi_report') or '{}')
        s['rating'] = None
        if (not s['on_sheet'] or s['data_changed'] or not report.get('complete')
                or s['state'] not in ('simulation','imported','rejected','retake')):
            continue
        hr = report.get('rest_hr')
        if hr is None and s.get('raw_features'):
            hr = pulse(json.loads(s['raw_features']))
        if hr and math.isfinite(hr) and hr > 0:
            status = reference.status_of(hr, spec).replace('border_', '')
            s['rating'] = {'normal':'Bình thường','low':'Thấp','high':'Cao'}.get(status)
            s['hr'] = hr
    return spec
