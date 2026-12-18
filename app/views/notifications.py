"""Thông báo kết quả sau đồng bộ: trang danh sách, cập nhật trực tiếp (thăm dò 15 s), đánh dấu đã xem."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import gsheet, notify
from ..db import audit, get_db, now_iso
from .auth import login_required, role_required

bp = Blueprint('notifications', __name__, url_prefix='/thong-bao')


def scope():
    """Nhân viên y tế / quản trị: mọi người bệnh. Người bệnh: chỉ của mình."""
    return None if g.user['role'] in ('admin', 'staff') else g.user


@bp.route('/')
@login_required
def index():
    level = request.args.get('level') or None
    only_new = request.args.get('moi') == '1'
    items = notify.feed(get_db(), user=scope(), unacked_only=only_new, level=level, limit=200)
    return render_template('notifications.html', items=items, level=level, only_new=only_new)


@bp.route('/poll')
@login_required
def poll():
    """JSON cho trang đầu: thông báo mới hơn after_id (HTML dựng sẵn) + trạng thái đồng bộ."""
    db = get_db()
    after = request.args.get('after', 0, type=int)
    items = notify.feed(db, user=scope(), after_id=after, limit=20)
    html = render_template('_notif_list.html', items=items, compact=request.args.get('compact') == '1')
    st = gsheet.status(db)
    unack = db.scalar('SELECT COUNT(*) FROM notifications WHERE ack_at IS NULL' +
                      ('' if scope() is None else ' AND user_id = ?'), [] if scope() is None else [g.user['id']])
    return dict(items=len(items), max_id=max([i['id'] for i in items], default=after), html=html,
                unacked=unack, sync=st)


@bp.route('/<int:nid>/da-xem', methods=['POST'])
@role_required('admin', 'staff')
def ack(nid):
    db = get_db()
    if not db.one('SELECT id FROM notifications WHERE id = ?', [nid]):
        abort(404)
    db.execute('UPDATE notifications SET ack_at = ?, ack_by = ? WHERE id = ? AND ack_at IS NULL',
               [now_iso(), g.user['username'], nid])
    if request.headers.get('X-Requested-With') == 'fetch':
        return dict(ok=True)
    return redirect(request.referrer or url_for('staff.overview'))


@bp.route('/da-xem-tat-ca', methods=['POST'])
@role_required('admin', 'staff')
def ack_all():
    db = get_db()
    n = db.scalar('SELECT COUNT(*) FROM notifications WHERE ack_at IS NULL')
    db.execute('UPDATE notifications SET ack_at = ?, ack_by = ? WHERE ack_at IS NULL', [now_iso(), g.user['username']])
    audit('ack_all_notifications', f'{n} thông báo', actor=g.user['username'])
    flash(f'Đã đánh dấu {n} thông báo là đã xem.', 'ok')
    return redirect(request.referrer or url_for('staff.overview'))
