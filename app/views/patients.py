"""Danh mục người bệnh: mã lấy theo session_id trên Google Sheet, tên mặc định "Người bệnh N"."""
import csv
from pathlib import Path
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..db import audit, get_db
from ..services import (ORIGINS, PROFILE_FIELDS, ValidationError, age_of, is_real_patient, profile_gaps, renumber_patients,
                        parse_profile_form, reanalyze_user, ensure_patient)
from .. import reference
from .auth import role_required

bp = Blueprint('patients', __name__, url_prefix='/nguoi-benh')

SQL = """
SELECT u.*,
  (SELECT COUNT(*) FROM measurements m WHERE m.user_id = u.id) AS n_meas,
  (SELECT MAX(measured_at) FROM measurements m WHERE m.user_id = u.id) AS last_meas,
  (SELECT m.level FROM measurements m WHERE m.user_id = u.id AND m.status = 'ok'
     ORDER BY m.measured_at DESC, m.id DESC LIMIT 1) AS last_level,
  (SELECT m.af_flag FROM measurements m WHERE m.user_id = u.id AND m.status = 'ok'
     ORDER BY m.measured_at DESC, m.id DESC LIMIT 1) AS last_af,
  (SELECT COUNT(*) FROM sheet_sessions s WHERE upper(s.code) = upper(u.code) AND s.on_sheet=1 AND s.state = 'waiting') AS n_waiting,
  (SELECT COUNT(*) FROM sheet_sessions s WHERE s.user_id=u.id AND s.on_sheet=1 AND s.state IN ('rejected','retake')) AS n_rejected
FROM users u WHERE u.role = 'user'
"""


@bp.route('/')
@role_required('admin', 'staff')
def index():
    q = request.args.get('q', '').strip().lower()
    filt = request.args.get('loc', '')
    # người bệnh mới nhất (số lớn nhất) ở trên cùng; dữ liệu mẫu không có số, tách riêng
    rows = get_db().query(SQL + ' ORDER BY (u.patient_no IS NULL), u.patient_no ASC, u.id ASC')
    signals = {}
    for item in get_db().query("SELECT session_id, user_id, n_rows, detail, sqi_report, updated_at FROM sheet_sessions WHERE on_sheet=1 AND state IN ('rejected','retake') AND user_id IS NOT NULL ORDER BY updated_at"):
        signals[item['user_id']] = item
    for r in rows:
        r['signal_check'] = signals.get(r['id'])
        r['gaps'] = profile_gaps(r)
        r['real'] = is_real_patient(r)
    demo = [r for r in rows if not r['real']]
    show_demo = filt == 'mau'
    rows = demo if show_demo else [r for r in rows if r['real']]
    from ..registry import by_code,paginate
    ledger=by_code(get_db(),history=True)
    if not show_demo:
        existing={r['code'].strip().upper() for r in rows}
        for code,visits in ledger.items():
            if code not in existing and visits[0]['state']=='simulation' and code.startswith('P') and visits[0]['sample']:
                rows.append(dict(code=code,full_name=visits[0]['sample']['name'],origin='sheet_view',
                    virtual=True,patient_no=None,n_waiting=0,n_rejected=0,n_meas=0,last_meas=None,
                    last_level=None,gaps=[],birth_year=None,male=None,height_cm=None))
    for r in rows:
        visits=ledger.get(r['code'].strip().upper(),[]) if not show_demo else []
        r.update(visits=visits,sort_code=r['code'],sort_name=r['full_name'],
                 rank=visits[0]['rank'] if visits else ('',0,r['last_meas'] or '',r['code']))
    from ..patient_summary import attach,present
    attach(get_db(),rows)
    total = len(rows) if not show_demo else sum(1 for r in get_db().query(SQL) if is_real_patient(r))
    counts = dict(gsheet=sum(r['origin'] == 'gsheet' for r in rows), thieu=sum(bool(r['gaps']) for r in rows),
                  can_kham=sum(r['last_level'] == 'CẦN KHÁM' for r in rows), dang_do=sum(r['n_waiting'] > 0 for r in rows),
                  mau=len(demo), thieu_tuoi=sum(_basic_missing(r) for r in rows))
    if q:
        rows = [r for r in rows if q in (r['code'] or '').lower() or q in (r['full_name'] or '').lower()
                or q == str(r['patient_no'])]
    if filt=='unmatched':
        rows=[r for r in rows if not r['visits']]
    elif filt == 'thieu':
        rows = [r for r in rows if r['gaps']]
    elif filt == 'gsheet':
        rows = [r for r in rows if r['origin'] == 'gsheet']
    elif filt == 'can_kham':
        rows = [r for r in rows if r['last_level'] == 'CẦN KHÁM']
    elif filt == 'dang_do':
        rows = [r for r in rows if r['n_waiting'] > 0]
    elif filt == 'thieu_tuoi':
        rows = [r for r in rows if _basic_missing(r)]
    rows,pg=paginate(rows,True)
    for r in rows:
        r['age'] = age_of(r)
        r['age_group'] = reference.AGE_GROUPS[reference.age_group(r['age'])][3] if r['age'] is not None else None
    present(get_db(),rows)
    from ..sheet_profiles import card,snapshot
    fields=snapshot(get_db())
    people={x['code'].upper():x for x in get_db().query("SELECT * FROM users WHERE role='user' AND code IS NOT NULL")}
    samples=[card(c,fields[c],people.get(c)) for c in [r['code'].upper() for r in rows] if c in fields] if g.user['role']=='admin' else []
    from ..services import natural_key

    samples=[p for p in samples if q in (p['code']+' '+p['name']).lower()]
    return render_template('patients.html', pg=pg,sheet_samples=samples, rejected_count=len(signals), show_demo=show_demo, rows=rows, total=total, counts=counts, q=q, loc=filt,
                           ORIGINS=ORIGINS, n_fields=len(PROFILE_FIELDS))


@bp.route('/danh-so-lai', methods=['POST'])
@role_required('admin')
def renumber():
    n = renumber_patients(get_db())
    audit('renumber_patients', f'{n} người bệnh', actor=g.user['username'])
    flash(f'Đã đánh số lại {n} người bệnh theo thứ tự phiên đo trên Google Sheet (Người bệnh 1 – {n}).', 'ok')
    return redirect(url_for('patients.index'))


def _basic_missing(r):
    return r.get('birth_year') is None or r.get('male') is None or not r.get('height_cm')


@bp.route('/<int:user_id>/tuoi', methods=['POST'])
@bp.route('/<int:user_id>/thong-tin', methods=['POST'])
@role_required('admin', 'staff')
def update_basic(user_id):
    """Bổ sung / sửa tuổi, giới tính, chiều cao ngay trong danh mục → đánh giá lại mọi lần đo theo ngưỡng nhóm tuổi và giới."""
    db = get_db()
    u = db.one("SELECT * FROM users WHERE id = ? AND role = 'user'", [user_id])
    if not u:
        abort(404, 'Không tìm thấy người bệnh.')
    back = request.form.get('next') or url_for('patients.index')
    if not back.startswith('/') or back.startswith('//'):
        back = url_for('patients.index')
    try:
        values = parse_clinical(request.form)
        update = {k:v for k,v in values.items() if u[k] != v}
        if update:
            db.update('users', user_id, update)
            n = reanalyze_user(db, {**u, **update})
            audit('update_basic', f"{u['code']} · {', '.join(update)}", actor=g.user['username'])
            flash(f"Đã lưu hồ sơ {u['code']}. Đã cập nhật {n} lần đo hợp lệ. SQI được tính độc lập.", 'ok')
    except ValidationError as exc:
        db.rollback()
        flash(str(exc), 'error')
    except Exception:
        db.rollback()
        raise
    return redirect(back)


def parse_clinical(form):
    for field in ('male','dm','htn'):
        if form.get(field,'') not in ('','0','1'):
            raise ValidationError('Giá trị không hợp lệ ở mục ' + PROFILE_FIELDS[field])
    if form.get('age','').strip() and not form['age'].strip().isdecimal():
        raise ValidationError('Tuổi phải là số nguyên.')
    parsed = parse_profile_form(form)
    return {key:parsed[key] for key in PROFILE_FIELDS
            if ('age' if key == 'birth_year' else key) in form}


@bp.post('/tao-mau')
@role_required('admin')
def create_sample():
    db = get_db()
    path = Path(__file__).resolve().parents[2]/'data'/'Ho_so_mo_phong_24.csv'
    added = 0
    with path.open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            code = row['code']
            if db.one('SELECT id FROM users WHERE upper(code)=?', [code]):
                continue
            ensure_patient(db,code,origin='seed',is_synthetic=1, full_name=row['name'],
                           notes='Hồ sơ tạo sẵn, không dùng cho người thật.',**parse_clinical(row))
            added += 1
    audit('demo_profiles', f'{added} hồ sơ mẫu', actor=g.user['username'])
    flash(f'Đã thêm {added} hồ sơ tạo sẵn. Không thay đổi hồ sơ từ Google Sheet.', 'ok')
    return redirect(url_for('patients.index',loc='mau'))


COLUMNS = ['session_id','age','male','height_cm','weight_kg','sbp','dm','htn']


@bp.get('/mau-ho-so.csv')
@role_required('admin','staff')
def blank_profiles():
    import io
    from flask import Response
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(COLUMNS)
    for row in get_db().query("""SELECT DISTINCT s.session_id, u.patient_no FROM sheet_sessions s JOIN users u
                ON s.user_id=u.id AND upper(s.session_id)=upper(u.code)
                WHERE u.role='user' AND u.is_synthetic=0 AND s.on_sheet=1 AND s.state NOT IN ('ignored','invalid')
                ORDER BY u.patient_no"""):
        code = row['session_id']
        if code.startswith('-'):
            code = "'" + code
        writer.writerow([code]+['']*7)
    return Response('\ufeff'+stream.getvalue(),content_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition':'attachment; filename=ho_so_can_bo_sung.csv','Cache-Control':'no-store'})


@bp.post('/bo-sung-csv')
@role_required('admin','staff')
def fill_profiles():
    import io
    db=get_db()
    back=redirect(url_for('patients.index'))
    file=request.files.get('profiles')
    if not file or request.form.get('verified')!='1':
        flash('Chọn CSV chứa thông tin thật đã xác minh.', 'error')
        return back
    pending=[]
    seen=set()
    try:
        raw=file.read(1000001)
        if len(raw)>1000000:
            raise ValidationError('Tệp vượt quá 1 MB.')
        text=raw.decode('utf-8-sig')
        reader=csv.DictReader(io.StringIO(text),delimiter=';' if text.startswith('session_id;') else ',',strict=True)
        if reader.fieldnames!=COLUMNS:
            raise ValidationError('Sai tiêu đề. Hãy dùng mẫu trống, không nhập tệp tạo sẵn.')
        for line,row in enumerate(reader,2):
            if None in row or None in row.values():
                raise ValidationError(f'Dòng {line} sai số cột.')
            code=row['session_id'].strip().upper()
            if code.startswith("'-"):
                code=code[1:]
            if not code or code in seen:
                raise ValidationError(f'Dòng {line} thiếu hoặc trùng mã.')
            seen.add(code)
            u=db.one("""SELECT u.* FROM users u JOIN sheet_sessions s ON s.user_id=u.id
                       WHERE upper(s.session_id)=? AND upper(u.code)=? AND u.role='user'
                       AND u.is_synthetic=0 AND s.on_sheet=1 AND s.state NOT IN ('invalid','ignored')""",[code,code])
            if not u:
                raise ValidationError(f'Dòng {line} không khớp mã trên Sheet.')
            data=parse_clinical(row)
            if any(v is not None and u[k] is not None and v!=u[k] for k,v in data.items()):
                raise ValidationError(f'Dòng {line} khác thông tin đã lưu. Sửa riêng trong danh mục.')
            add={k:v for k,v in data.items() if v is not None and u[k] is None}
            if add:
                pending.append((u,add))
        for u,add in pending:
            clause=', '.join(k+' = ?' for k in add)
            guard=' AND '.join(k+' IS NULL' for k in add)
            if db.execute('UPDATE users SET '+clause+' WHERE id = ? AND '+guard,[*add.values(),u['id']]).rowcount!=1:
                raise ValidationError('Hồ sơ vừa thay đổi, vui lòng kiểm tra lại.')
            reanalyze_user(db,db.one('SELECT * FROM users WHERE id=?',[u['id']]))
        audit('fill_profiles',f'{len(pending)} hồ sơ',actor=g.user['username'])
        db.commit()
    except (ValidationError,UnicodeError,csv.Error) as exc:
        db.rollback()
        flash('Chưa lưu dòng nào. '+(str(exc) if isinstance(exc,ValidationError) else 'Kiểm tra CSV UTF-8.'),'error')
        return back
    except Exception:
        db.rollback()
        raise
    flash(f'Đã bổ sung {len(pending)} hồ sơ. Trạng thái SQI không đổi.', 'ok')
    return back


@bp.post('/kiem-tra-lai')
@role_required('admin')
def retry_rejected():
    db=get_db()
    n=db.execute("""UPDATE sheet_sessions SET state='waiting', detail='Chờ kiểm tra lại sóng từ Sheet'
                  WHERE on_sheet=1 AND state IN ('rejected','retake') AND measurement_id IS NULL AND user_id IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM measurements m WHERE m.session_id=sheet_sessions.session_id)""").rowcount
    audit('retry_rejected',f'{n} phiên',actor=g.user['username'])
    flash(f'Đã đưa {n} phiên vào hàng chờ. Lượt đồng bộ kế tiếp sẽ đọc lại dữ liệu. Các lần đo đã lưu được giữ nguyên.', 'ok')
    return redirect(url_for('admin.gsheet_page'))


@bp.route('/ket-qua/<sid>')
@role_required('admin','staff')
def sheet_detail(sid):
    from ..registry import prepare
    from ..ai_service import SQI_MIN
    db=get_db()
    v=db.one("SELECT * FROM sheet_sessions WHERE session_id=? AND state NOT IN ('ignored','invalid')",[sid])
    if not v: abort(404)
    prepare(db,[v])
    from ..patient_summary import present
    item=dict(latest=v,id=v.get('user_id'))
    present(db,[item])
    return render_template('visit_detail.html',v=v,limit=SQI_MIN,item=item)

@bp.get('/lich-su-chi-so/<code>')
@role_required('admin','staff')
def index_history(code):
    from ..registry import by_code
    from ..patient_summary import present
    db=get_db()
    u=db.one("SELECT * FROM users WHERE role='user' AND upper(code)=upper(?)",[code])
    visits=by_code(db,history=True).get(code.upper(),[])
    if not u and not visits: abort(404)
    entries=[]
    seen=set()
    for v in visits:
        if v['state'] not in ('imported','rejected','retake','simulation'): continue
        if v['state']!='simulation' and (not u or u['id']!=v['user_id']): continue
        if v['measurement_id']: seen.add(v['measurement_id'])
        entries.append(dict(latest=v,id=v['user_id'],stamp=v['stamp'],line=v['line'],
                            test=v['state']=='simulation',rank=v['rank']))
    if u:
        for m in db.query('SELECT id,measured_at,source FROM measurements WHERE user_id=?',[u['id']]):
            if m['id'] in seen: continue
            entries.append(dict(id=u['id'],latest=dict(state='imported',measurement_id=m['id']),
                                stamp=m['measured_at'],line=0,test=bool(u['is_synthetic']),
                                rank=(m['measured_at'],0,'',str(m['id']))))
    entries.sort(key=lambda e:e['rank'],reverse=True)
    present(db,entries)
    last={}
    for e in reversed(entries):
        group=e['test']
        e['numbers']={x['key']:x for x in e['metrics']}
        e['delta']={}
        if not e['numbers']: continue
        prev=last.get(group,{})
        for key,x in e['numbers'].items():
            if key in prev:
                e['delta'][key]=x['value']-prev[key]['value']
        last[group]=e['numbers']
    return render_template('index_history.html',entries=entries,code=code,u=u)
