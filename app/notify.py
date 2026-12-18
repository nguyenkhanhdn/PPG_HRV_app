"""
Thông báo kết quả sau mỗi lần nhập phiên đo: đánh giá từng chỉ số theo bảng tham chiếu (thấp / giới hạn /
bình thường / cao) cùng mức khuyến nghị của AI. Hiển thị ở trang đầu và cập nhật trực tiếp.
"""
import json

from . import reference
from .db import now_iso

LEVEL_SEV = {'CẦN KHÁM': 2, 'THEO DÕI': 1, 'BÌNH THƯỜNG': 0}


def build(features, clin, status, res, specs, new_patient=False, missing=None):
    """Nội dung thông báo (dict, lưu dạng JSON)."""
    ev = reference.evaluate(features, clin, specs)
    body = dict(status=status, level=res.get('level'), auto=res.get('auto'), p_cvd=res.get('p_cvd'),
                af=bool(features.get('AF_flag')), error=res.get('error'), sqi=features.get('SQI'),
                rows=pack(ev['rows']), counts=ev['counts'], new_patient=new_patient, missing_profile=missing or [],
                age=ev['age'], age_note=ev['age_note'], age_group=ev.get('age_group'), male=(clin or {}).get('male'))
    return body


def pack(items):
    """Mỗi dòng: chỉ số – giá trị đo / ngưỡng chuẩn y khoa – kết luận (Thấp / Bình thường / Cao)."""
    return [dict(key=i['key'], label=i['label'], value=i['value_text'], standard=i['standard'], unit=i['unit'],
                 status=i['status'], status_label=i['status_label'], text=i['text'], project=i['project'],
                 age_based=i.get('age_based', False), age_missing=i.get('age_missing', False), basis=i.get('basis', ''))
            for i in items]


def severity(status, body):
    if status != 'ok':
        return 1
    sev = LEVEL_SEV.get(body.get('level'), 0)
    if body['af'] or body['counts'].get('low') or body['counts'].get('high'):
        sev = max(sev, 1)
    return sev


def create(db, user, measurement_id, session_id, features, clin, status, res, specs, new_patient=False, missing=None):
    body = build(features, clin, status, res, specs, new_patient, missing)
    return db.insert('notifications', dict(
        created_at=now_iso(), user_id=user['id'], measurement_id=measurement_id, session_id=session_id,
        severity=severity(status, body), level=res.get('level') if status == 'ok' else 'CẦN ĐO LẠI',
        body=json.dumps(body, ensure_ascii=False)))


def load(row, db=None):
    row = dict(row)
    row['body'] = json.loads(row['body'])
    if 'rows' not in row['body'] and db is not None and row.get('measurement_id'):
        upgrade(db, row)                       # thông báo tạo bởi phiên bản trước: dựng lại bảng so chuẩn
    row['body'].setdefault('rows', [])
    row['body'].setdefault('counts', {})
    return row


def upgrade(db, row):
    m = db.one('SELECT features, result FROM measurements WHERE id = ?', [row['measurement_id']])
    if not m:
        return
    res = json.loads(m['result'] or '{}')
    ev = reference.evaluate(json.loads(m['features']), res.get('clinical') or {}, reference.current(db))
    row['body'].update(rows=pack(ev['rows']), counts=ev['counts'])


def refresh_user(db, user):
    """
    Dựng lại bảng so chuẩn của mọi thông báo của một người bệnh (sau khi bổ sung / sửa tuổi hoặc hồ sơ), vì ngưỡng
    của SDNN, RMSSD, E–I, mức tăng nhịp khi đứng phụ thuộc tuổi. Giữ nguyên trạng thái "đã xem".
    """
    from .services import profile_gaps
    specs = reference.current(db)
    gaps = profile_gaps(user)
    n = 0
    for row in db.query('SELECT n.id, n.body, m.features, m.result, m.status FROM notifications n '
                        'JOIN measurements m ON m.id = n.measurement_id WHERE n.user_id = ?', [user['id']]):
        old = json.loads(row['body'])
        res = json.loads(row['result'] or '{}')
        body = build(json.loads(row['features']), res.get('clinical') or {}, row['status'], res, specs,
                     new_patient=old.get('new_patient', False), missing=gaps)
        db.update('notifications', row['id'], dict(
            body=json.dumps(body, ensure_ascii=False), severity=severity(row['status'], body),
            level=res.get('level') if row['status'] == 'ok' else 'CẦN ĐO LẠI'))
        n += 1
    return n


FEED_SQL = """SELECT n.*, u.code, u.full_name, u.patient_no FROM notifications n JOIN users u ON u.id = n.user_id"""


def feed(db, user=None, unacked_only=False, after_id=None, limit=30, level=None):
    sql, params = FEED_SQL + ' WHERE 1 = 1', []
    if user is not None:
        sql += ' AND n.user_id = ?'
        params.append(user['id'])
    if unacked_only:
        sql += ' AND n.ack_at IS NULL'
    if after_id:
        sql += ' AND n.id > ?'
        params.append(int(after_id))
    if level:
        sql += ' AND n.level = ?'
        params.append(level)
    sql += ' ORDER BY n.created_at DESC, n.id DESC LIMIT ?'      # kết quả mới nhất ở trên cùng
    params.append(int(limit))
    return [load(r, db) for r in db.query(sql, params)]
