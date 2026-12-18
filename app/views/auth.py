"""Đăng nhập, đăng xuất, đổi mật khẩu và các decorator phân quyền."""
import time
from functools import wraps

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import audit, get_db

bp = Blueprint('auth', __name__)
MAX_FAIL, WINDOW = 5, 300


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for('auth.login', next=request.full_path if request.method == 'GET' else None))
        if g.user['must_change_pw'] and request.endpoint not in ('auth.change_password', 'auth.logout'):
            flash('Vui lòng đổi mật khẩu trước khi tiếp tục.', 'warn')
            return redirect(url_for('auth.change_password'))
        return view(*a, **kw)
    return wrapped


def role_required(*roles):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if g.user['role'] not in roles:
                abort(403, 'Tài khoản của bạn không có quyền dùng chức năng này.')
            return view(*a, **kw)
        return wrapped
    return deco


def _fails():
    """Chống dò mật khẩu: {khóa: [thời điểm thất bại]} – lưu trong bộ nhớ của tiến trình."""
    return current_app.extensions.setdefault('login_failures', {})


def _blocked(key):
    now = time.time()
    f = _fails()
    f[key] = [t for t in f.get(key, []) if now - t < WINDOW]
    return len(f[key]) >= MAX_FAIL


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if g.user:
        return redirect(url_for('main.home'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        key = (request.remote_addr, username.lower())
        if _blocked(key):
            flash('Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau 5 phút.', 'error')
            return render_template('login.html'), 429
        db = get_db()
        u = db.one('SELECT * FROM users WHERE lower(username) = lower(?)', [username])
        if u and u['is_active'] and u.get('can_login', 1) and check_password_hash(u['password_hash'], request.form.get('password', '')):
            _fails().pop(key, None)
            csrf = session.get('csrf')
            session.clear()
            session.permanent = True
            session.update(uid=u['id'], pwv=u['password_hash'][-12:], csrf=csrf)
            audit('login', u['username'], actor=u['username'])
            nxt = request.args.get('next', '')
            return redirect(nxt if nxt.startswith('/') and not nxt.startswith('//') else url_for('main.home'))
        _fails().setdefault(key, []).append(time.time())
        audit('login_failed', username)
        get_db().commit()
        flash('Tên đăng nhập hoặc mật khẩu không đúng.', 'error')
    return render_template('login.html')


@bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('auth.login'))


@bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        old, new, again = (request.form.get(k, '') for k in ('old', 'new', 'again'))
        if not check_password_hash(g.user['password_hash'], old):
            flash('Mật khẩu hiện tại không đúng.', 'error')
        elif len(new) < 8:
            flash('Mật khẩu mới cần ít nhất 8 ký tự.', 'error')
        elif new != again:
            flash('Hai lần nhập mật khẩu mới không khớp.', 'error')
        elif new == old:
            flash('Mật khẩu mới phải khác mật khẩu cũ.', 'error')
        else:
            h = generate_password_hash(new)
            get_db().update('users', g.user['id'], dict(password_hash=h, must_change_pw=0))
            session['pwv'] = h[-12:]
            audit('change_password', g.user['username'], actor=g.user['username'])
            flash('Đã đổi mật khẩu.', 'ok')
            return redirect(url_for('main.home'))
    return render_template('change_password.html')
