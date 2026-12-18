"""Choose one visit for the list and keep profile completion independent."""
import json
from . import reference
from ml.phase_quality import LIMIT

def attach(db, rows):
    saved={}
    for m in db.query('SELECT id,user_id,measured_at FROM measurements ORDER BY measured_at DESC,id DESC'):
        saved.setdefault(m['user_id'],[]).append(m)
    for r in rows:
        visits=r['visits']
        ids={v['measurement_id'] for v in visits if v.get('measurement_id')}
        other=[m for m in saved.get(r.get('id'),[]) if m['id'] not in ids]
        actual=[x for x in visits if x['state']!='simulation']
        v=actual[0] if actual else (visits[0] if visits and not other else {})
        when=v.get('stamp')
        if not when and v.get('measurement_id'):
            when=next((m['measured_at'] for m in saved.get(r.get('id'),[]) if m['id']==v['measurement_id']),None)
            if when==v.get('first_seen_at'): when=None
        if other and (not v or other[0]['measured_at']>(when or v.get('first_seen_at') or '')):
            v=dict(measurement_id=other[0]['id'],state='imported')
            when=other[0]['measured_at']
        r.update(latest=v,when=when,total_runs=len(other)+sum(x['state'] in
                 ('simulation','imported','rejected','retake') for x in visits))
        r['rank']=(when or v.get('stamp') or '',v.get('line') or 0,v.get('first_seen_at') or '',r['code'])

def state(v,tech,m):
    if not v: return ''
    if v.get('data_changed'): return 'Cần kiểm tra'
    if v['state']=='waiting': return 'Đang đo'
    if v['state']=='abandoned': return 'Cần đo lại'
    if v['state']=='error': return 'Cần kiểm tra'
    score=tech.get('sqi',m.get('sqi'))
    if (score is not None and score<LIMIT) or any(
            x.get('sqi') is not None and x['sqi']<LIMIT for x in tech.get('phases',{}).values()):
        return 'Cần đo lại'
    if m.get('status')=='ok': return 'Đã phân tích'
    if tech.get('complete') or (score is not None and score>=LIMIT): return 'Đã phân tích chỉ số'
    return 'Cần kiểm tra'

def present(db,rows):
    specs=reference.current(db)
    for r in rows:
        v=r['latest']
        m={}
        if v.get('measurement_id') and r.get('id'):
            m=db.one('SELECT * FROM measurements WHERE id=? AND user_id=?',[v['measurement_id'],r['id']]) or {}
        tech=json.loads(v.get('sqi_report') or '{}')
        label=state(v,tech,m)
        r.update(stage=label,metrics=[],action='',mid=m.get('id'))
        r['all_metrics']=[]
        test=v.get('state')=='simulation' or r.get('is_synthetic')
        if label=='Cần đo lại':
            r['action']='Kiểm tra cảm biến và thực hiện lại lượt đo.'
        elif label=='Cần kiểm tra':
            r['action']='Xem chi tiết và đối chiếu dữ liệu đầu vào.'
        elif label in ('Đã phân tích','Đã phân tích chỉ số'):
            features=json.loads(m.get('features') or '{}') or dict(tech.get('indices_v1',{}))
            clinical=json.loads(m.get('result') or '{}').get('clinical') or tech.get('clinical') or {}
            if not m and tech.get('complete'):
                for phase in tech.get('phases',{}).values():
                    for k,val in phase.get('metrics',{}).items(): features.setdefault(k,val)
                if tech.get('rest_hr'): features['meanNN']=60000/tech['rest_hr']
                if not test and not clinical: clinical=dict(age=r.get('age'),male=r.get('male'))
            ev=reference.evaluate(features,clinical,specs)
            r['all_metrics']=[x for x in ev['items'] if x['medical'] and x['value'] is not None and x['key']!='AF_flag']
            r['metrics']=[x for x in ev['rows'] if x['key'] in ('HR','SDNN','RMSSD','sbp','EI_diff','r30_15','dHR_stand')]
            flags=[x['key'] for x in r['metrics'] if x['status'] in ('low','high')]
            if not r['all_metrics']:
                r.update(stage='Cần kiểm tra',action='Chưa có chỉ số hợp lệ. Kiểm tra dữ liệu đầu vào.')
            elif test:
                r['action']='Đối chiếu với lượt thử trước. Không dùng để kết luận sức khỏe.'
            elif flags:
                r['action']='Đo lại khi nghỉ yên. Nếu vẫn ngoài ngưỡng, trao đổi với nhân viên y tế.'
            else:
                r['action']='Tiếp tục theo dõi và so sánh với lần đo tiếp theo.'
            if not test and (m.get('level')=='CẦN KHÁM' or m.get('af_flag') or features.get('AF_flag')):
                r['action']='Xem kết quả và trao đổi với bác sĩ.'
