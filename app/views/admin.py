"""Quản trị: người dùng, mô hình AI, nhật ký hệ thống."""
import secrets

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .. import ai_service
from ..db import audit, get_db
from .. import gsheet
from ..services import CODE_RE, ROLES, ValidationError, create_user, parse_profile_form
from .auth import role_required

bp = Blueprint('admin', __name__, url_prefix='/admin')


@bp.route('/users')
@role_required('admin')
def users():
    q = request.args.get('q', '').strip()
    role = request.args.get('role', '')
    sql = """SELECT u.*, (SELECT COUNT(*) FROM measurements m WHERE m.user_id = u.id) AS n_meas,
             (SELECT MAX(measured_at) FROM measurements m WHERE m.user_id = u.id) AS last_meas FROM users u WHERE 1 = 1"""
    params = []
    if q:
        sql += ' AND (lower(u.username) LIKE ? OR lower(u.code) LIKE ? OR lower(COALESCE(u.full_name, \'\')) LIKE ?)'
        params += [f'%{q.lower()}%'] * 3
    if role in ROLES:
        sql += ' AND u.role = ?'
        params.append(role)
    rows = get_db().query(sql + ' ORDER BY u.role, u.code', params)
    return render_template('admin_users.html', rows=rows, q=q, role=role, ROLES=ROLES)


@bp.route('/users/new', methods=['GET', 'POST'])
@role_required('admin')
def user_new():
    if request.method == 'POST':
        f = request.form
        try:
            uid = create_user(get_db(), f.get('username'), f.get('password', ''), role=f.get('role', 'user'),
                              code=f.get('code'), must_change_pw=1, **parse_profile_form(f))
            audit('create_user', f'{f.get("username")} ({f.get("role")})', actor=g.user['username'])
            flash('Đã tạo tài khoản. Người dùng sẽ được yêu cầu đổi mật khẩu khi đăng nhập lần đầu.', 'ok')
            return redirect(url_for('admin.user_edit', user_id=uid))
        except ValidationError as e:
            flash(str(e), 'error')
    return render_template('admin_user_form.html', u=request.form.to_dict() if request.method == 'POST' else {},
                           ROLES=ROLES, creating=True, suggested=secrets.token_urlsafe(9))


def _admin_count(db):
    return db.scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1")


@bp.route('/users/<int:user_id>', methods=['GET', 'POST'])
@role_required('admin')
def user_edit(user_id):
    db = get_db()
    u = db.one('SELECT * FROM users WHERE id = ?', [user_id])
    if not u:
        abort(404, 'Không tìm thấy người dùng.')
    if request.method == 'POST':
        f = request.form
        action = f.get('action', 'save')
        try:
            if action == 'reset_password':
                pw = f.get('new_password', '')
                if len(pw) < 8:
                    raise ValidationError('Mật khẩu cần ít nhất 8 ký tự')
                db.update('users', user_id, dict(password_hash=generate_password_hash(pw), must_change_pw=1, can_login=1))
                audit('reset_password', u['username'], actor=g.user['username'])
                flash('Đã đặt lại mật khẩu; người dùng phải đổi khi đăng nhập.', 'ok')
            elif action == 'delete':
                if user_id == g.user['id']:
                    raise ValidationError('Không thể tự xóa tài khoản đang đăng nhập')
                if u['role'] == 'admin' and u['is_active'] and _admin_count(db) <= 1:
                    raise ValidationError('Phải còn ít nhất một quản trị viên')
                for m in db.query('SELECT session_id FROM measurements WHERE user_id = ? AND session_id IS NOT NULL', [user_id]):
                    gsheet.mark_ignored(db, m['session_id'], f'Người bệnh {u["code"]} đã bị xóa – không nhập lại')
                db.execute('DELETE FROM notifications WHERE user_id = ?', [user_id])
                db.execute('DELETE FROM measurements WHERE user_id = ?', [user_id])
                db.execute('DELETE FROM users WHERE id = ?', [user_id])
                audit('delete_user', u['username'], actor=g.user['username'])
                flash(f'Đã xóa tài khoản {u["username"]} và toàn bộ lần đo.', 'ok')
                return redirect(url_for('admin.users'))
            else:
                role = f.get('role', u['role'])
                active = 1 if f.get('is_active') == '1' else 0
                if role not in ROLES:
                    raise ValidationError('Vai trò không hợp lệ')
                losing_admin = u['role'] == 'admin' and u['is_active'] and (role != 'admin' or not active)
                if losing_admin and (user_id == g.user['id'] or _admin_count(db) <= 1):
                    raise ValidationError('Không thể hạ quyền/khóa chính mình hoặc quản trị viên cuối cùng')
                code = (f.get('code') or '').strip()
                if not CODE_RE.match(code):
                    raise ValidationError('Mã người dùng gồm 1–60 ký tự: chữ không dấu, số, dấu . _ -')
                if db.one('SELECT id FROM users WHERE upper(code) = upper(?) AND id <> ?', [code, user_id]):
                    raise ValidationError(f'Mã "{code}" đã được dùng cho tài khoản khác')
                db.update('users', user_id, dict(role=role, is_active=active, code=code, **parse_profile_form(f)))
                from ..services import reanalyze_user
                reanalyze_user(db, db.one('SELECT * FROM users WHERE id = ?', [user_id]))
                if code!=u['code']:
                    audit('change_code',f"#{user_id} {u['code']} → {code}",actor=g.user['username'])
                audit('update_user', u['username'], actor=g.user['username'])
                flash('Đã lưu.', 'ok')
        except ValidationError as e:
            flash(str(e), 'error')
        return redirect(url_for('admin.user_edit', user_id=user_id))
    n_meas = db.scalar('SELECT COUNT(*) FROM measurements WHERE user_id = ?', [user_id])
    from ..sheet_profiles import snapshot
    from ..services import natural_key
    taken={r['code'].strip().upper() for r in db.query('SELECT code FROM users')}
    available=sorted((c for c in snapshot(db) if c not in taken and CODE_RE.fullmatch(c)
                      and not c.startswith('SIM-')),key=natural_key) if u['role']=='user' else []
    return render_template('admin_user_form.html', available=available,u=u, ROLES=ROLES, creating=False, n_meas=n_meas,
                           suggested=secrets.token_urlsafe(9))


@bp.route('/gsheet', methods=['GET', 'POST'])
@role_required('admin', 'staff')
def gsheet_page():
    db = get_db()
    if request.method == 'POST':
        action = request.form.get('action')
        if action in ('save_url', 'auto') and g.user['role'] != 'admin':
            abort(403, 'Chỉ quản trị viên được đổi cấu hình đồng bộ.')
        if action == 'save_url':
            url = request.form.get('url', '').strip()
            try:
                gsheet.parse_url(url)
                gsheet.set_setting(db, 'gsheet_url', url)
                audit('gsheet_url', url, actor=g.user['username'])
                flash('Đã lưu đường dẫn Google Sheet.', 'ok')
            except gsheet.SheetError as e:
                flash(str(e), 'error')
        elif action == 'auto':
            secs = request.form.get('seconds', type=int) or current_app.config['AUTO_SYNC_SECONDS'] or 15
            secs = min(max(secs, 10), 3600)
            on = request.form.get('enabled') == '1'
            gsheet.set_setting(db, 'auto_sync', '1' if on else '0')
            gsheet.set_setting(db, 'auto_sync_seconds', str(secs))
            audit('gsheet_auto', f'{"bật" if on else "tắt"} – {secs} s', actor=g.user['username'])
            flash(f'Đã {"bật" if on else "tắt"} đồng bộ tự động' + (f' mỗi {secs} giây.' if on else '.'), 'ok')
        elif action == 'sync':
            rep = gsheet.sync(db, current_app.config['TZ'], owner=f'web:{g.user["username"]}')
            if rep['busy']:
                flash('Một lượt đồng bộ khác đang chạy – kết quả sẽ hiện sau vài giây.', 'warn')
            elif not rep['ok']:
                flash('Không đồng bộ được: ' + rep['error'], 'error')
            else:
                n = len(rep['imported'])
                flash(f'Đồng bộ xong: {rep["n_sessions"]} phiên trên sheet, {len(rep.get("new_patients", []))} hồ sơ mới, {n} phiên được xử lý.'
                      + (' ' + rep['note'] if rep.get('note') else ''), 'ok')
            audit('gsheet_sync', rep.get('error') or f'{len(rep["imported"])} phiên mới', actor=g.user['username'])
        elif action == 'review_phases':
            sid = request.form.get('session_id','')
            if not gsheet.SESSION_RE.fullmatch(sid) or not db.one(
                    'SELECT session_id FROM sheet_sessions WHERE session_id = ?', [sid]):
                abort(404)
            try:
                src, _, _ = gsheet.open_source(gsheet.sheet_url(db))
                src, aliases, blocked, _ = gsheet.prepare_snapshot(src,db)
                if sid in blocked:
                    raise ValueError(blocked[sid])
                data = src.session(sid)
                if data is None or data.empty:
                    raise ValueError('Không tìm thấy phiên trên tab đang dùng.')
                features, info = gsheet.ppg_session.analyze(data)
                if not info.get('phases'):
                    raise ValueError('Tính năng này dành cho PPG 10 Hz.')
                clean, _ = ai_service.clean_features(features)
                return render_template('phase_review.html', sid=aliases.get(sid,{}).get('source',sid), features=features, sg=info, demo=sid in aliases, sheet_demo=sid in aliases,
                                       issue=ai_service.quality_issue(clean))
            except (gsheet.SheetError, ValueError) as exc:
                flash(str(exc), 'error')
        elif action == 'reprocess':
            sid = request.form.get('session_id', '')
            if db.one("SELECT session_id FROM sheet_sessions WHERE session_id = ? AND on_sheet=1 AND state!='simulation'", [sid]):
                gsheet.reprocess(db, sid)
                audit('gsheet_reprocess', sid, actor=g.user['username'])
                flash(f'Phiên {sid} sẽ được phân tích lại ở lượt đồng bộ kế tiếp.', 'ok')
        return redirect(url_for('admin.gsheet_page'))
    state = request.args.get('state', '')
    sql = ('SELECT s.*, u.full_name, u.patient_no, m.features AS raw_features FROM sheet_sessions s LEFT JOIN measurements m ON m.id=s.measurement_id LEFT JOIN users u ON u.id = s.user_id')
    if state=='history':
        condition,params='s.on_sheet=0',[]
    elif state=='rejected':
        condition,params="s.on_sheet=1 AND s.state IN ('rejected','retake')",[]
    elif state:
        condition,params='s.on_sheet=1 AND s.state=?',[state]
    else:
        condition,params="s.on_sheet=1 AND s.state NOT IN ('invalid','ignored')",[]
    rows=db.query(sql+' WHERE '+condition+' ORDER BY s.session_id',params)
    counts={r['state']:r['n'] for r in db.query('SELECT state,COUNT(*) AS n FROM sheet_sessions WHERE on_sheet=1 GROUP BY state')}
    counts['rejected']=counts.get('rejected',0)+counts.pop('retake',0)
    visible=sum(n for k,n in counts.items() if k not in ('invalid','ignored'))
    history=db.scalar('SELECT COUNT(*) FROM sheet_sessions WHERE on_sheet=0')
    enabled, interval = gsheet.auto_settings(db, current_app.config['AUTO_SYNC_SECONDS'] or 15)
    from ..registry import prepare,paginate
    spec=prepare(db,rows)
    match=request.args.get('code','').strip().upper()
    if match:
        rows=[s for s in rows if s['display_code'].upper()==match]
    rows,pg=paginate(rows)
    return render_template('admin_gsheet.html', hr_spec=spec,pg=pg, url=gsheet.sheet_url(db), visible=visible, history=history, rows=rows, counts=counts, state=state,
                           STATE_LABEL=gsheet.STATE_LABEL, sync=gsheet.status(db), enabled=enabled, interval=interval,
                           running=bool(current_app.config['AUTO_SYNC_SECONDS']),
                           patient_mode=gsheet.patient_mode(db), PATIENT_MODES=gsheet.PATIENT_MODES)


@bp.route('/models')
@role_required('admin', 'staff')
def models():
    from ml.runtime import ModelUnavailable
    try:
        M = ai_service.models()
    except ModelUnavailable as exc:
        return render_template('model_status.html', reason=str(exc))
    return render_template('admin_models.html', sk_version=ai_service.runtime.sklearn.__version__, metrics=ai_service.metrics(), colsA=M['colsA'], colsB=M['colsB'],
                           origin=M.get('data_origin'), trained_at=M.get('trained_at'),
                           coef=sorted(M['B_coef'].items(), key=lambda kv: -abs(kv[1])), labels=ai_service.FACTOR_LABEL)


@bp.route('/audit')
@role_required('admin')
def audit_log():
    rows = get_db().query('SELECT * FROM audit_log ORDER BY id DESC LIMIT 200')
    return render_template('admin_audit.html', rows=rows)


@bp.route('/thu-sqi', methods=['GET','POST'])
@role_required('admin','staff')
def demo_sqi():
    from pathlib import Path
    import csv
    root = Path(__file__).resolve().parents[2]/'data'
    with (root/'SQI_SIM_24.csv').open(encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    if request.method=='POST':
        sid = request.form.get('session_id')
        if sid not in {r['session_id'] for r in rows}:
            abort(404)
        data = gsheet.read_table((root/'PPG_SIM_24.csv').read_bytes())
        f,info=gsheet.ppg_session.analyze(data[data.session_id==sid])
        clean,_=ai_service.clean_features(f)
        return render_template('phase_review.html',sid=sid,features=f,sg=info,demo=True,
                               issue=ai_service.quality_issue(clean))
    return render_template('demo_sqi.html',rows=rows)
