"""Trang của nhân viên y tế / trạm y tế xã: tổng quan và danh sách người cần tái khám."""
from flask import Blueprint, render_template, request

from .. import ai_service, gsheet, notify
from ..db import get_db
from ..services import load_measurement
from .auth import role_required

bp = Blueprint('staff', __name__, url_prefix='/staff')

LATEST_SQL = """
SELECT m.*, u.code, u.full_name, u.username, u.phone, u.birth_year, u.is_synthetic
FROM measurements m JOIN users u ON u.id = m.user_id
WHERE m.status = 'ok' AND m.id = (
    SELECT m2.id FROM measurements m2 WHERE m2.user_id = m.user_id AND m2.status = 'ok'
    ORDER BY m2.measured_at DESC, m2.id DESC LIMIT 1)
"""


@bp.route('/')
@role_required('admin', 'staff')
def overview():
    db = get_db()
    level = request.args.get('level', '')
    q = request.args.get('q', '').strip()
    rows = [load_measurement(r) for r in db.query(LATEST_SQL)]
    counts = {lv: sum(1 for r in rows if r['level'] == lv) for lv in ai_service.LEVELS}
    n_af = sum(1 for r in rows if r['af_flag'])
    if level in ai_service.LEVELS:
        rows = [r for r in rows if r['level'] == level]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r['code'] or '').lower() or ql in (r['full_name'] or '').lower()
                or ql in (r['username'] or '').lower()]
    rows.sort(key=lambda r: (r['measured_at'], r['id']), reverse=True)     # người có kết quả mới nhất ở trên cùng
    stats = dict(users=db.scalar("SELECT COUNT(*) FROM users WHERE role = 'user'"),
                 measured=sum(counts.values()), total_meas=db.scalar('SELECT COUNT(*) FROM measurements'),
                 retake=db.scalar("SELECT COUNT(*) FROM sheet_sessions WHERE on_sheet=1 AND state IN ('rejected', 'retake')"), af=n_af)
    notes = notify.feed(db, unacked_only=True, limit=30)
    stats['unacked'] = db.scalar('SELECT COUNT(*) FROM notifications WHERE ack_at IS NULL')
    stats['waiting'] = db.scalar("SELECT COUNT(*) FROM sheet_sessions WHERE on_sheet=1 AND state = 'waiting'")
    stats['new_patients'] = db.scalar("SELECT COUNT(*) FROM users WHERE role = 'user' AND origin = 'gsheet'")
    last_id = db.scalar('SELECT MAX(id) FROM notifications') or 0
    return render_template('staff_overview.html', rows=rows, counts=counts, stats=stats, level=level, q=q,
                           notes=notes, last_notif_id=last_id, sync=gsheet.status(db))
