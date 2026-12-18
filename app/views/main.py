"""Trang của người dùng: bảng điều khiển, lịch sử đo, thêm lần đo, hồ sơ."""
import secrets
import csv
import io
import json

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template,
                   request, url_for)

from .. import ai_service, gsheet, ingest, notify, reference, trends
from ..db import audit, get_db
from ..services import (ValidationError, profile_gaps, load_measurement, local_to_utc_iso, new_token, parse_profile_form,
                        reanalyze_user, record_measurement)
from .auth import login_required

bp = Blueprint('main', __name__)


def is_staff():
    return g.user['role'] in ('admin', 'staff')


def target_user(user_id=None):
    """Người dùng đang được xem: chính mình, hoặc người khác nếu là nhân viên y tế / quản trị."""
    if user_id is None or user_id == g.user['id']:
        return g.user
    if not is_staff():
        abort(403, 'Bạn chỉ xem được dữ liệu của chính mình.')
    u = get_db().one('SELECT * FROM users WHERE id = ?', [user_id])
    if not u:
        abort(404, 'Không tìm thấy người dùng.')
    return u


def user_measurements(uid):
    rows = get_db().query('SELECT * FROM measurements WHERE user_id = ? ORDER BY measured_at, id', [uid])
    return [load_measurement(r) for r in rows]




@bp.route('/')
@login_required
def home():
    if is_staff():                     # trang đầu của nhân viên y tế / quản trị: thông báo + danh sách theo dõi
        return redirect(url_for('staff.overview'))
    return dashboard_for(g.user)


@bp.route('/users/<int:user_id>')
@login_required
def user_dashboard(user_id):
    return dashboard_for(target_user(user_id))


def dashboard_for(u):
    ms = user_measurements(u['id'])
    ok = [m for m in ms if m['status'] == 'ok']
    latest = ok[-1] if ok else None
    last_any = ms[-1] if ms else None
    tr = trends.analyze(ms)
    db = get_db()
    ev = None
    if last_any:          # đánh giá chỉ số của lần đo mới nhất (kể cả lần cần đo lại – để thấy SQI thấp)
        clin = last_any['result'].get('clinical') or ai_service.clinical_from_user(u, int(last_any['measured_at'][:4]))
        ev = reference.evaluate(last_any['features'], clin, reference.current(db))
    notes = notify.feed(db, user=u, limit=1)
    from ..registry import by_code
    visits=by_code(db).get(u['code'].upper(),[]) if g.user['role'] in ('staff','admin') else []
    pending=db.query('''SELECT r.sid,r.created_at FROM intake_runs r LEFT JOIN sheet_sessions s
                       ON r.sid=s.session_id WHERE r.user_id=? AND (s.session_id IS NULL OR s.state='waiting')
                       ORDER BY r.created_at DESC,r.sid DESC LIMIT 5''',[u['id']]) if is_staff() else []
    return render_template('dashboard.html', pending_runs=pending,sheet_visits=visits, u=u, latest=latest, last_any=last_any, n_total=len(ms), n_ok=len(ok),
                           recent=list(reversed(ms))[:8], trend=tr, trend_json=json.dumps(tr['items'], ensure_ascii=False),
                           gaps=profile_gaps(u), viewing_other=u['id'] != g.user['id'], ev=ev,
                           last_notif_id=notes[0]['id'] if notes else 0, sync=gsheet.status(db),
                           waiting=db.query("SELECT * FROM sheet_sessions WHERE on_sheet=1 AND upper(code) = upper(?) AND state = 'waiting'",
                                            [u['code']]))


@bp.route('/users/<int:user_id>/measurements')
@login_required
def history(user_id):
    u = target_user(user_id)
    ms = list(reversed(user_measurements(u['id'])))
    return render_template('history.html', u=u, ms=ms, viewing_other=u['id'] != g.user['id'])


@bp.route('/users/<int:user_id>/measurements.csv')
@login_required
def export_csv(user_id):
    u = target_user(user_id)
    keys = list(ai_service.FEATURES)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['ma', 'thoi_gian_utc', 'nguon', 'trang_thai', 'muc_khuyen_nghi', 'than_kinh_tu_chu', 'nguy_co_tim_mach',
                'nghi_rung_nhi'] + keys)
    for m in user_measurements(u['id']):
        w.writerow([u['code'], m['measured_at'], m['source'], m['status'], m['level'] or '',
                    ai_service.AUTO[m['auto_class']] if m['auto_class'] is not None else '',
                    '' if m['p_cvd'] is None else round(m['p_cvd'], 4), m['af_flag']]
                   + [m['features'].get(k, '') for k in keys])
    audit('export_csv', u['code'], actor=g.user['username'])
    return Response('﻿' + buf.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="{u["code"]}_lan_do.csv"'})


@bp.route('/measurements/<int:mid>')
@login_required
def measurement(mid):
    row = get_db().one('SELECT * FROM measurements WHERE id = ?', [mid])
    if not row:
        abort(404, 'Không tìm thấy lần đo.')
    u = target_user(row['user_id'])
    m = load_measurement(row)
    clin = m['result'].get('clinical') or ai_service.clinical_from_user(u, int(m['measured_at'][:4]))
    ev = reference.evaluate(m['features'], clin, reference.current(get_db()))
    return render_template('measurement.html', u=u, m=m, ev=ev, viewing_other=u['id'] != g.user['id'])


@bp.route('/measurements/<int:mid>/delete', methods=['POST'])
@login_required
def measurement_delete(mid):
    db = get_db()
    row = db.one('SELECT * FROM measurements WHERE id = ?', [mid])
    if not row:
        abort(404)
    if row['user_id'] != g.user['id'] and g.user['role'] != 'admin':
        abort(403, 'Chỉ chủ tài khoản hoặc quản trị viên được xóa lần đo.')
    db.execute('DELETE FROM measurements WHERE id = ?', [mid])
    gsheet.mark_ignored(db, row['session_id'], f'Lần đo đã bị {g.user["username"]} xóa – không nhập lại')
    audit('delete_measurement', f'#{mid} user {row["user_id"]}', actor=g.user['username'])
    flash('Đã xóa lần đo.', 'ok')
    return redirect(url_for('main.history', user_id=row['user_id']))


@bp.route('/users/<int:user_id>/measurements/new', methods=['GET', 'POST'])
@login_required
def measurement_new(user_id):
    u = target_user(user_id)
    if is_staff():
        if session.get('manual_id')!=user_id or (request.method=='GET' and not request.args.get('ready')):
            if request.method=='POST': abort(403)
            return render_template('intake.html',code=u['code'])
    if request.method=='POST' and request.form.get('patient_code','').strip().upper()!=u['code'].upper():
        abort(403,'Mã không khớp hồ sơ. Vui lòng kiểm tra lại.')
    form = {}
    if request.method == 'POST':
        form = request.form
        db = get_db()
        try:
            when = None
            if form.get('measured_at'):
                when = local_to_utc_iso(form['measured_at'], current_app.config['TZ'])
            if form.get('mode') == 'upload':
                file = request.files.get('file')
                if not file or not file.filename:
                    raise ValidationError('Chưa chọn tệp.')
                sessions = ingest.parse_upload(file.filename, file.read(),
                                               session_id=(form.get('session_id') or '').strip() or None)
                file_sid=sessions[0].get('session_id','')
                if intake.RESERVED.fullmatch(file_sid):
                    raise ValidationError('Mã đo trên Sheet cần dùng chức năng đồng bộ để tránh ghi trùng.')
                if file_sid and db.one("SELECT id FROM users WHERE upper(code)=upper(?) AND id<>?",[file_sid,u['id']]):
                    raise ValidationError('Mã trong tệp thuộc người bệnh khác.')
                raw, src = sessions[0]['features'], 'upload'
            else:
                raw = {k: form.get(k) for k in ai_service.FEATURES if (form.get(k) or '').strip() != ''}
                raw = {k: v.replace(',', '.') for k, v in raw.items()}
                raw['AF_flag'] = form.get('AF_flag') == '1'
                src = 'manual'
            mid, status, res = record_measurement(db, u, raw, src, when)
            if mid is None:
                audit('reject_measurement', f'{src} user {u["code"]}: {res.get("error", "")[:120]}', actor=g.user['username'])
                raise ValidationError('Không lưu – ' + (res.get('error') or 'tín hiệu không đủ chất lượng.'))
            session.pop('manual_id',None)
            audit('new_measurement', f'#{mid} {src} user {u["code"]}', actor=g.user['username'])
            flash('Đã lưu và phân tích lần đo.', 'ok')
            return redirect(url_for('main.measurement', mid=mid))
        except (ValidationError, ingest.IngestError, ValueError) as e:
            flash(str(e), 'error')
    return render_template('measurement_new.html', u=u, groups=ai_service.GROUPS, form=form,
                           viewing_other=u['id'] != g.user['id'])


@bp.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    return profile_for(g.user)


@bp.route('/users/<int:user_id>/profile', methods=['GET', 'POST'])
@login_required
def user_profile(user_id):
    return profile_for(target_user(user_id))


def profile_for(u):
    db = get_db()
    if request.method == 'POST':
        if request.form.get('action') == 'new_token':
            db.update('users', u['id'], dict(device_token=new_token()))
            audit('new_device_token', u['code'], actor=g.user['username'])
            flash('Đã tạo mã thiết bị mới. Hãy cập nhật vào thiết bị đo.', 'ok')
        else:
            try:
                data = parse_profile_form(request.form)
                db.update('users', u['id'], data)
                fresh = db.one('SELECT * FROM users WHERE id = ?', [u['id']])
                n = reanalyze_user(db, fresh)
                audit('update_profile', u['code'], actor=g.user['username'])
                flash('Đã lưu hồ sơ.' + (f' Đã phân tích lại {n} lần đo theo hồ sơ mới.' if n else ''), 'ok')
            except ValidationError as e:
                flash(str(e), 'error')
                return render_template('profile.html', u={**u, **request.form.to_dict()}, viewing_other=u['id'] != g.user['id'])
        return redirect(url_for('main.user_profile', user_id=u['id']) if u['id'] != g.user['id'] else url_for('main.profile'))
    return render_template('profile.html', u=u, viewing_other=u['id'] != g.user['id'])


# ------------------------------------------------------------------ Bác sĩ AI (trò chuyện về kết quả đo)
@bp.route('/bac-si-ai')
@login_required
def my_chat():
    return chat_page(g.user)


@bp.route('/users/<int:user_id>/bac-si-ai')
@login_required
def user_chat(user_id):
    return chat_page(target_user(user_id))


def chat_page(u):
    from .. import chat
    db = get_db()
    ms = user_measurements(u['id'])
    ctx = chat.context(db, u, ms)
    return render_template('chat.html', u=u, msgs=chat.history(db, u['id']), suggestions=chat.SUGGESTIONS,
                           backend=chat.backend_label(), ctx=ctx, viewing_other=u['id'] != g.user['id'])


@bp.route('/users/<int:user_id>/bac-si-ai/hoi', methods=['POST'])
@login_required
def chat_ask(user_id):
    from .. import chat
    u = target_user(user_id)
    db = get_db()
    q = (request.form.get('q') or (request.get_json(silent=True) or {}).get('q') or '').strip()
    if not q:
        return dict(error='Câu hỏi trống'), 400
    msg, mode = chat.reply(db, u, user_measurements(u['id']), q, g.user['username'])
    if request.form.get('q') and not request.headers.get('X-Requested-With'):
        return redirect(url_for('main.user_chat', user_id=u['id']) + '#cuoi')
    return dict(answer=msg['content'], mode=mode, id=msg['id'])


@bp.route('/users/<int:user_id>/bac-si-ai/xoa', methods=['POST'])
@login_required
def chat_clear(user_id):
    u = target_user(user_id)
    db = get_db()
    db.execute('DELETE FROM chat_messages WHERE user_id = ?', [u['id']])
    db.commit()
    flash('Đã xóa cuộc trò chuyện.', 'ok')
    return redirect(url_for('main.user_chat', user_id=u['id']))

from flask import session
from .. import intake
from ..services import CODE_RE, age_of, ensure_patient, is_real_patient, PROFILE_FIELDS
from .auth import role_required

@bp.route('/do-moi', methods=['GET','POST'])
@role_required('admin','staff')
def intake_start():
    from .patients import parse_clinical
    db=get_db()
    form=request.form
    code=form.get('code','').strip().upper()
    if request.method=='GET':
        return render_template('intake.html')
    if not CODE_RE.fullmatch(code) or code.startswith(('SIM-','DO-')):
        flash('Nhập đúng mã người bệnh, không dùng mã lần đo hoặc mã thử.', 'error')
        return render_template('intake.html',code=code)
    u=db.one("SELECT * FROM users WHERE upper(code)=?",[code])
    if u and (u['role']!='user' or not is_real_patient(u) or not u['is_active']):
        flash('Mã này không thuộc hồ sơ người bệnh đang hoạt động.', 'error')
        return render_template('intake.html')
    def version():
        import hashlib
        return hashlib.sha256(json.dumps([u.get(k) for k in ['id','full_name',*PROFILE_FIELDS]] if u else []).encode()).hexdigest()
    if form.get('step')!='save':
        session.pop('manual_id',None)
        session['intake']=[code,version(),secrets.token_hex(12)]
        values=dict(u or {})
        values['age']=age_of(u)
    else:
        token=session.get('intake')
        if not token or token!=[code,version(),form.get('nonce')]:
            flash('Hồ sơ hoặc phiên làm việc đã thay đổi. Vui lòng tra cứu lại.', 'warn')
            return redirect(url_for('main.intake_start'))
        values=form
        try:
            changes=parse_clinical(form)
            changes={k:v for k,v in changes.items() if v is not None and (not u or u[k]!=v)}
            name=form.get('full_name','').strip()
            if len(name)>120: raise ValidationError('Tên tối đa 120 ký tự.')
            if name and (not u or u['full_name']!=name): changes['full_name']=name
            if not u and not changes: raise ValidationError('Hãy nhập tên hoặc ít nhất một chỉ số đã xác minh.')
            if not u:
                u,created=ensure_patient(db,code,origin='admin',**changes)
                if not created: raise ValidationError('Mã vừa được tạo. Hãy tra cứu lại.')
            elif changes:
                db.update('users',u['id'],changes)
                u.update(changes)
            key='sheet_owned_'+str(u['id'])+'_'+u['code']
            owned=json.loads(gsheet.get_setting(db,key,'{}'))
            if owned:
                gsheet.set_setting(db,key,json.dumps({k:v for k,v in owned.items() if k not in changes}))
            audit('intake',code+' · '+','.join(changes),actor=g.user['username'])
            session.pop('intake',None)
            if form.get('source')=='manual':
                session['manual_id']=u['id']
                return redirect(url_for('main.measurement_new',user_id=u['id'],ready=1))
            sid=intake.issue(db,u)
            audit('start_run',sid+' · '+code,actor=g.user['username'])
            return redirect(url_for('main.run_sheet',sid=sid))
        except ValidationError as exc:
            db.rollback()
            flash(str(exc),'error')
    return render_template('intake.html',code=code,found=bool(u),values=values,nonce=session['intake'][2])

@bp.route('/do-moi/<sid>',methods=['GET','POST'])
@role_required('admin','staff')
def run_sheet(sid):
    db=get_db()
    run=intake.resolve(db,sid)
    if not run: abort(404)
    if request.method=='POST':
        rep=gsheet.sync(db,current_app.config['TZ'],owner='intake:'+g.user['username'])
        if rep.get('busy'): flash('Hệ thống đang đồng bộ. Hãy kiểm tra lại sau ít giây.','warn')
        elif not rep.get('ok'): flash(rep.get('error') or 'Không đọc được Sheet.','error')
        else: flash('Đã kiểm tra Google Sheet.','ok')
        return redirect(url_for('main.run_sheet',sid=sid))
    s=db.one('SELECT * FROM sheet_sessions WHERE session_id=? AND on_sheet=1',[sid])
    u=target_user(run['user_id'])
    from ..patient_summary import present
    item=dict(latest=s or {},id=u['id'])
    present(db,[item])
    return render_template('run_sheet.html',item=item,u=u,s=s,sid=sid,profile=json.loads(run['clinical']),
                           labels=gsheet.STATE_LABEL,enabled=gsheet.auto_settings(db,current_app.config['AUTO_SYNC_SECONDS'] or 15)[0] and current_app.config['AUTO_SYNC_SECONDS'])
