"""
Ứng dụng Flask: tầm soát nguy cơ tim mạch & rối loạn thần kinh tự chủ từ PPG/HRV.
Tầng ② (máy chủ IoT + AI) và ③ (người dùng) trong sơ đồ kiến trúc của đề tài.
"""
import json
import os
import secrets
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Flask, abort, g, render_template, request, session

from . import ai_service, reference
from .db import Database, close_db, get_db, now_iso

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _secret_key(instance):
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    path = os.path.join(instance, 'secret_key')
    if not os.path.exists(path):
        os.makedirs(instance, exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    return open(path).read().strip()


def create_app(config=None):
    app = Flask(__name__, instance_path=os.path.join(BASE, 'instance'))
    app.config.update(
        DATABASE_URL=os.environ.get('DATABASE_URL', 'sqlite:///' + os.path.join(BASE, 'instance', 'tamsoat.db')),
        TIMEZONE=os.environ.get('APP_TIMEZONE', 'Asia/Ho_Chi_Minh'),
        MAX_CONTENT_LENGTH=40 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1',
        PERMANENT_SESSION_LIFETIME=8 * 3600,
        ADMIN_USERNAME=os.environ.get('ADMIN_USERNAME', 'admin'),
        ADMIN_PASSWORD=os.environ.get('ADMIN_PASSWORD', 'Admin@12345'),
        AUTO_SYNC_SECONDS=int(os.environ.get('AUTO_SYNC_SECONDS', 15)),
    )
    app.config.update(config or {})
    if not app.config.get('SECRET_KEY'):
        app.config['SECRET_KEY'] = _secret_key(app.instance_path)
    tz = ZoneInfo(app.config['TIMEZONE'])
    app.config['TZ'] = tz

    # ---------- khởi tạo CSDL + tài khoản quản trị đầu tiên
    with app.app_context():
        db = Database(app.config['DATABASE_URL'])
        db.create_schema()
        if not db.one("SELECT id FROM users WHERE role = 'admin'"):
            if db.one('SELECT id FROM users WHERE lower(username) = lower(?)', [app.config['ADMIN_USERNAME']]):
                # tên admin đã có nhưng không còn quyền quản trị: không tự đổi gì, chỉ nhắc cách khôi phục
                app.logger.warning('Không có tài khoản quản trị nào. Chạy: python scripts/reset_admin.py')
            else:
                from .services import create_user
                create_user(db, app.config['ADMIN_USERNAME'], app.config['ADMIN_PASSWORD'], role='admin',
                            full_name='Quản trị hệ thống', must_change_pw=1)
        db.close()
    app.teardown_appcontext(close_db)

    # ---------- phiên đăng nhập + CSRF
    @app.before_request
    def load_user():
        g.user = None
        uid = session.get('uid')
        if uid:
            u = get_db().one('SELECT * FROM users WHERE id = ? AND is_active = 1', [uid])
            if u and session.get('pwv') == u['password_hash'][-12:]:
                g.user = u
            else:
                session.clear()
        if request.method == 'POST' and not request.path.startswith('/api/'):
            token = session.get('csrf')
            if not token or not secrets.compare_digest(token, request.form.get('csrf_token', '')):
                abort(400, 'Phiên làm việc hết hạn hoặc yêu cầu không hợp lệ (CSRF). Hãy tải lại trang.')

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'DENY')
        resp.headers.setdefault('Referrer-Policy', 'same-origin')
        return resp

    def csrf_token():
        if 'csrf' not in session:
            session['csrf'] = secrets.token_hex(16)
        return session['csrf']

    # ---------- bộ lọc hiển thị
    def fmt_dt(iso, fmt='%d/%m/%Y %H:%M'):
        if not iso:
            return ''
        return datetime.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).astimezone(tz).strftime(fmt)

    @app.template_global()
    def sheet_card(u):
        from .sheet_profiles import card,snapshot
        from .db import get_db
        code=u['code'].upper()
        data=snapshot(get_db())
        if code in data:
            return card(code,data[code],get_db().one('SELECT * FROM users WHERE id=?',[u['id']]))

    def fmt_num(v, nd=1):
        if v is None:
            return '—'
        return f'{v:.{nd}f}'.replace('.', ',')

    @app.template_filter('mdlite')
    def _mdlite(text):
        """Markdown tối giản cho tin nhắn trò chuyện: **đậm**, dòng '- ' thành danh sách; mọi HTML đều bị thoát."""
        from markupsafe import Markup, escape
        import re as _re
        out, items = [], []
        for line in str(text or '').split('\n'):
            h = _re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', str(escape(line)))
            if line.lstrip().startswith('- '):
                items.append(h.lstrip()[2:])
                continue
            if items:
                out.append('<ul>' + ''.join(f'<li>{i}</li>' for i in items) + '</ul>')
                items = []
            if h.strip():
                out.append(f'<p>{h}</p>')
        if items:
            out.append('<ul>' + ''.join(f'<li>{i}</li>' for i in items) + '</ul>')
        return Markup(''.join(out))

    def _age_of(u, year=None):
        try:
            return (year or datetime.now(tz).year) - int(u['birth_year']) if u and u.get('birth_year') else None
        except (TypeError, ValueError):
            return None

    def _todisplay(v, spec):
        d = reference.to_display(v, spec)
        return round(d) if spec.get('scale') == 'ln1p' else round(d, 4)

    app.jinja_env.filters.update(todisplay=_todisplay, fromjson=lambda s: json.loads(s) if s else {}, dt=fmt_dt, num=fmt_num, pct=lambda v: '—' if v is None else f'{v * 100:.0f}%')
    app.jinja_env.globals.update(csrf_token=csrf_token, AUTO=ai_service.AUTO, FEATURES=ai_service.FEATURES,
                                 level_class=lambda lv: {'CẦN KHÁM': 'red', 'THEO DÕI': 'amber', 'BÌNH THƯỜNG': 'green'}.get(lv, 'grey'),
                                 now_local=lambda: datetime.now(tz), REF_STATUS=reference.STATUS,
                                 age_of=lambda u, year=None: _age_of(u, year))

    from .views import admin, api, auth, info, main, notifications, patients, staff
    for bp in (auth.bp, main.bp, staff.bp, admin.bp, api.bp, info.bp, notifications.bp, patients.bp):
        app.register_blueprint(bp)

    @app.route('/favicon.ico')
    def favicon():
        return '', 204

    from ml.runtime import ModelUnavailable

    @app.errorhandler(ModelUnavailable)
    def model_unavailable(exc):
        if request.path.startswith('/api/'):
            return {'error': str(exc)}, 503
        return render_template('error.html', code=503, title='AI chưa sẵn sàng', message=str(exc)), 503

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def http_error(e):
        if request.path.startswith('/api/'):
            return {'error': e.description}, e.code
        titles = {400: 'Yêu cầu không hợp lệ', 403: 'Không có quyền truy cập', 404: 'Không tìm thấy', 413: 'Tệp quá lớn'}
        return render_template('error.html', code=e.code, title=titles.get(e.code, 'Lỗi'), message=e.description), e.code

    from . import scheduler
    scheduler.start(app)
    return app
