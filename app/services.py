"""Nghiệp vụ dùng chung cho web, đồng bộ Google Sheet, API và script nạp dữ liệu."""
import json
import re
import secrets
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash

from . import ai_service, reference
from .db import now_iso

ROLES = {'admin': 'Quản trị', 'staff': 'Nhân viên y tế', 'user': 'Người bệnh'}
ORIGINS = {'admin': 'Quản trị tạo', 'gsheet': 'Tự tạo từ Google Sheet', 'seed': 'Dữ liệu mẫu'}
USERNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{3,40}$')
CODE_RE = re.compile(r'^[A-Za-z0-9_.-]{1,60}$')


class ValidationError(ValueError):
    pass


def new_token():
    return secrets.token_urlsafe(24)


def create_user(db, username, password, role='user', **fields):
    username = (username or '').strip()
    if not USERNAME_RE.match(username):
        raise ValidationError('Tên đăng nhập gồm 3–40 ký tự: chữ không dấu, số, dấu . _ -')
    if role not in ROLES:
        raise ValidationError('Vai trò không hợp lệ')
    if len(password or '') < 8:
        raise ValidationError('Mật khẩu cần ít nhất 8 ký tự')
    if db.one('SELECT id FROM users WHERE lower(username) = lower(?)', [username]):
        raise ValidationError(f'Tên đăng nhập "{username}" đã tồn tại')
    code = (fields.pop('code', None) or '').strip() or None
    if code and not CODE_RE.match(code):
        raise ValidationError('Mã người dùng gồm 1–60 ký tự: chữ không dấu, số, dấu . _ (không có dấu cách)')
    if code and db.one('SELECT id FROM users WHERE upper(code) = upper(?)', [code]):
        raise ValidationError(f'Mã "{code}" đã tồn tại')
    if role == 'user' and is_real_patient(fields):   # người bệnh thật: số thứ tự tăng dần, tên mặc định "Người bệnh N"
        fields['patient_no'] = next_patient_no(db)
        fields['full_name'] = fields.get('full_name') or f'Người bệnh {fields["patient_no"]:02d}'
    row = dict(username=username, password_hash=generate_password_hash(password), role=role,
               code=code or 'TMP-' + secrets.token_hex(6), device_token=new_token(), created_at=now_iso(), **fields)
    uid = db.insert('users', row)
    if not code:
        db.update('users', uid, dict(code=f'BN-{uid:04d}'))
    return uid


def is_real_patient(u):
    """Dữ liệu mẫu / tạo sẵn không chiếm số thứ tự người bệnh."""
    return not u.get('is_synthetic') and u.get('origin') != 'seed'


DEFAULT_NAME = re.compile(r'^Người bệnh \d+$')
NATURAL = re.compile(r'(\d+)')


def natural_key(s):
    """Sắp xếp tự nhiên: P2-1 trước P10-1; không phân biệt hoa thường."""
    return [int(t) if t.isdigit() else t.lower() for t in NATURAL.split(s or '')]


def renumber_patients(db):
    """
    Đánh số lại người bệnh 1, 2, 3… theo thứ tự phiên đo trên Google Sheet:
      - thứ tự = lúc phiên đầu tiên của người bệnh xuất hiện trên sheet, cùng lượt thì theo session_id (sắp tự nhiên);
        người bệnh chưa có phiên trên sheet xếp sau, theo thời điểm tạo;
      - người bệnh còn tên mặc định "Người bệnh N" được đổi tên theo số mới; tên đã sửa tay giữ nguyên;
      - dữ liệu mẫu / tạo sẵn không có số (tên mặc định đổi thành "Người mẫu <mã>").
    Trả về số người bệnh được đánh số.
    """
    users = db.query("SELECT * FROM users WHERE role = 'user'")
    first = {}
    for r in db.query('SELECT session_id, code, first_seen_at FROM sheet_sessions WHERE code IS NOT NULL'):
        k = (r['first_seen_at'], natural_key(r['session_id']))
        c = r['code'].upper()
        if c not in first or k < first[c]:
            first[c] = k
    for r in db.query('SELECT u.code, m.session_id, m.created_at FROM measurements m JOIN users u ON u.id = m.user_id '
                      'WHERE m.session_id IS NOT NULL'):
        c = r['code'].upper()
        k = (r['created_at'], natural_key(r['session_id']))
        if c not in first:
            first[c] = k
    real = [u for u in users if is_real_patient(u)]

    def order(u):
        f = first.get(u['code'].upper())
        if f:                                   # có phiên trên sheet: theo lúc xuất hiện, rồi theo session_id
            return (0, f[0], f[1], u['id'])
        return (1, u['created_at'], natural_key(u['code']), u['id'])
    real.sort(key=order)
    db.execute("UPDATE users SET patient_no = NULL WHERE role = 'user'")       # tránh trùng khi đổi số
    for i, u in enumerate(real, 1):
        upd = dict(patient_no=i)
        if not u['full_name'] or DEFAULT_NAME.match(u['full_name']):
            upd['full_name'] = f'Người bệnh {i:02d}'
        db.update('users', u['id'], upd)
    for u in users:
        if not is_real_patient(u) and (not u['full_name'] or DEFAULT_NAME.match(u['full_name'])):
            db.update('users', u['id'], dict(full_name=f'Người mẫu {u["code"]}'))
    if db.one("SELECT key FROM settings WHERE key = 'patient_seq'"):
        db.execute("UPDATE settings SET value = ? WHERE key = 'patient_seq'", [str(len(real))])
    else:
        db.execute("INSERT INTO settings (key, value) VALUES ('patient_seq', ?)", [str(len(real))])
    return len(real)


def next_patient_no(db):
    """Số thứ tự người bệnh kế tiếp (sau lần đánh số gần nhất, không dùng lại số của người bệnh đã xóa)."""
    r = db.one("SELECT value FROM settings WHERE key = 'patient_seq'")
    seq = int(r['value']) if r else 0
    no = max(seq, db.scalar('SELECT MAX(patient_no) FROM users') or 0) + 1
    if r:
        db.execute("UPDATE settings SET value = ? WHERE key = 'patient_seq'", [str(no)])
    else:
        db.execute("INSERT INTO settings (key, value) VALUES ('patient_seq', ?)", [str(no)])
    return no


def username_for(db, code):
    base = re.sub(r'[^a-z0-9_.-]', '', code.lower())[:34] or 'nb'
    base = base if len(base) >= 3 else f'nb-{base}'
    name, k = base, 1
    while db.one('SELECT id FROM users WHERE lower(username) = ?', [name]):
        k += 1
        name = f'{base}-{k}'
    return name


def ensure_patient(db, code, origin='gsheet', **fields):
    """
    Tìm người bệnh theo mã (không phân biệt hoa thường); chưa có thì tạo mới với tên "Người bệnh N".
    Người bệnh tự tạo CHƯA có mật khẩu đăng nhập (can_login = 0) – quản trị viên cấp khi cần.
    Trả về (hàng users, đã_tạo_mới).
    """
    code = (code or '').strip().upper()
    if not CODE_RE.match(code):
        raise ValidationError(f'Mã người bệnh "{code}" không hợp lệ (1–60 ký tự: chữ không dấu, số, . _ -)')
    u = db.one('SELECT * FROM users WHERE upper(code) = ?', [code])
    if u:
        if u['role'] != 'user':
            raise ValidationError(f'Mã {code} đang thuộc tài khoản {ROLES[u["role"]].lower()}, không gán được lần đo')
        if origin == 'gsheet' and not is_real_patient(u):
            raise ValidationError(f'Mã {code} trùng dữ liệu mẫu. Cần kiểm tra mã trước khi nhập.')
        if u.get('patient_no') is None and is_real_patient(u):
            number = next_patient_no(db)
            values = {'patient_no': number}
            if not u['full_name'] or DEFAULT_NAME.fullmatch(u['full_name']):
                values['full_name'] = f'Người bệnh {number:02d}'
            db.update('users', u['id'], values)
            u.update(values)
        return u, False
    fields.setdefault('origin', origin)
    uid = create_user(db, username_for(db, code), secrets.token_urlsafe(24), role='user', code=code,
                      can_login=0, **fields)
    return db.one('SELECT * FROM users WHERE id = ?', [uid]), True


PROFILE_FIELDS = dict(birth_year='tuổi', male='giới', height_cm='chiều cao', weight_kg='cân nặng',
                      sbp='huyết áp tâm thu', dm='đái tháo đường', htn='tăng huyết áp')


def profile_gaps(u):
    """Các trường hồ sơ lâm sàng còn thiếu (mô hình AI cần để đánh giá chính xác)."""
    return [lab for k, lab in PROFILE_FIELDS.items() if u.get(k) is None]


MIN_AGE, MAX_AGE = 10, 110


def age_of(u, year=None):
    """Tuổi hiện tại (hoặc tại năm `year`) từ năm sinh lưu trong hồ sơ."""
    if not u or not u.get('birth_year'):
        return None
    return (year or datetime.now().year) - u['birth_year']


def birth_year_from(age, birth_year, this_year):
    """
    Hồ sơ lưu năm sinh; người dùng nhập TUỔI (hoặc năm sinh). Tuổi được đổi ra năm sinh = năm nay − tuổi, nên tuổi
    tại mỗi lần đo = năm đo − năm sinh và tự tăng theo thời gian. Nhập cả hai mà lệch quá 1 năm thì báo lỗi.
    """
    if age is None:
        return birth_year
    if birth_year is not None and this_year - birth_year in (age, age + 1):
        return birth_year                       # năm sinh khớp tuổi (chưa / đã qua sinh nhật) → giữ năm sinh
    if birth_year is not None and birth_year != this_year - age:
        raise ValidationError(f'Tuổi {age} không khớp năm sinh {birth_year} – sửa một trong hai hoặc xóa năm sinh')
    return this_year - age


def set_age(db, user, age):
    """Cập nhật tuổi người bệnh rồi phân tích lại mọi lần đo và dựng lại thông báo. Trả về số lần đo đã phân tích lại."""
    return set_basic(db, user, age, user.get('male'), user.get('height_cm'))[0]


def set_basic(db, user, age, male, height_cm):
    """
    Cập nhật tuổi, giới tính, chiều cao (các yếu tố chọn ngưỡng chuẩn và đầu vào mô hình) rồi phân tích lại mọi lần đo
    và dựng lại thông báo. Trả về (số lần đo đã phân tích lại, có thay đổi hay không).
    """
    if age is not None and not MIN_AGE <= age <= MAX_AGE:
        raise ValidationError(f'Tuổi phải trong khoảng {MIN_AGE}–{MAX_AGE}')
    if male not in (None, 0, 1):
        raise ValidationError('Giới tính không hợp lệ')
    if height_cm is not None and not 100 <= height_cm <= 230:
        raise ValidationError('Chiều cao phải trong khoảng 100–230 cm')
    this_year = datetime.now().year
    by = user.get('birth_year')
    if age is None:
        by = None
    elif by is None or this_year - by not in (age, age + 1):
        by = this_year - age
    upd = dict(birth_year=by, male=male, height_cm=height_cm)
    if all(user.get(k) == v for k, v in upd.items()):
        return 0, False
    db.update('users', user['id'], upd)
    fresh = db.one('SELECT * FROM users WHERE id = ?', [user['id']])
    return reanalyze_user(db, fresh), True


def parse_profile_form(form):
    """Đọc và kiểm tra các trường hồ sơ cá nhân + lâm sàng từ biểu mẫu."""
    def num(name, lo, hi, label, integer=False):
        raw = (form.get(name) or '').strip().replace(',', '.')
        if raw == '':
            return None
        try:
            v = float(raw)
        except ValueError:
            raise ValidationError(f'{label}: giá trị không hợp lệ')
        if not lo <= v <= hi:
            raise ValidationError(f'{label} phải trong khoảng {lo}–{hi}')
        return int(v) if integer else v

    def tri(name):
        v = form.get(name, '')
        return int(v) if v in ('0', '1') else None

    this_year = datetime.now().year
    return dict(
        full_name=(form.get('full_name') or '').strip()[:120] or None,
        email=(form.get('email') or '').strip()[:120] or None,
        phone=(form.get('phone') or '').strip()[:30] or None,
        birth_year=birth_year_from(num('age', MIN_AGE, MAX_AGE, 'Tuổi', integer=True),
                                   num('birth_year', this_year - MAX_AGE, this_year - MIN_AGE, 'Năm sinh', integer=True),
                                   this_year),
        male=tri('male'),
        height_cm=num('height_cm', 100, 230, 'Chiều cao (cm)'),
        weight_kg=num('weight_kg', 25, 250, 'Cân nặng (kg)'),
        sbp=num('sbp', 70, 260, 'Huyết áp tâm thu (mmHg)'),
        dm=tri('dm'), htn=tri('htn'),
        notes=(form.get('notes') or '').strip()[:1000] or None,
    )


def record_measurement(db, user, raw_features, source, measured_at=None, session_id=None, extra=None):
    """
    Chuẩn hóa gói đặc trưng, chạy AI, lưu một lần đo. Trả về (id, status, result).
    Phiên tín hiệu kém (status 'retake') KHÔNG được lưu – bị loại khỏi dữ liệu: id = None, result['error'] = lý do.
    measured_at: chuỗi ISO UTC 'YYYY-MM-DDTHH:MM:SSZ' (mặc định: bây giờ).
    session_id: mã phiên trên Google Sheet; extra: thông tin bổ sung lưu kèm kết quả (ví dụ chất lượng tín hiệu).
    """
    feats, errors = ai_service.clean_features(raw_features)
    core = [k for k in feats if k in ai_service.FEATURES and k != 'SQI']
    low_sqi = feats.get('SQI') is not None and feats['SQI'] < ai_service.SQI_MIN
    if len(core) < 4 and not low_sqi:
        raise ValidationError('Gói đặc trưng không đủ dữ liệu' + (': ' + '; '.join(errors) if errors else ''))
    measured_at = measured_at or now_iso()
    year = int(measured_at[:4])
    clin = ai_service.clinical_from_user(user, year)
    status, res = ai_service.analyze(feats, clin, specs=reference.current(db))
    if errors:
        res.setdefault('warnings', []).extend('Bỏ qua giá trị bất thường: ' + e for e in errors)
    if extra:
        res.update(extra)
        res.setdefault('warnings', []).extend((extra.get('signal') or {}).get('notes', []))
    if status != 'ok':
        return None, status, res
    mid = db.insert('measurements', dict(
        user_id=user['id'], measured_at=measured_at, source=source, status=status, session_id=session_id,
        sqi=feats.get('SQI'),
        features=json.dumps(feats), auto_class=res.get('auto_class'), p_cvd=res.get('p_cvd'),
        af_flag=int(bool(feats.get('AF_flag'))), level=res.get('level'),
        result=json.dumps(res, ensure_ascii=False), created_at=now_iso()))
    return mid, status, res


def reanalyze_user(db, user):
    """Chạy lại AI cho mọi lần đo của người dùng (sau khi cập nhật hồ sơ lâm sàng)."""
    n = 0
    for m in db.query('SELECT id, measured_at, features, result,session_id FROM measurements WHERE user_id = ?', [user['id']]):
        feats = json.loads(m['features'])
        from .intake import resolve
        run=resolve(db,m['session_id'] or '')
        at_visit={**user,**json.loads(run['clinical'])} if run and run['user_id']==user['id'] else user
        status, res = ai_service.analyze(feats, ai_service.clinical_from_user(at_visit, int(m['measured_at'][:4])),
                                         specs=reference.current(db))
        old = json.loads(m['result']) if m.get('result') else {}
        if old.get('signal'):                     # giữ thông tin chất lượng tín hiệu của phiên từ Google Sheet
            res['signal'] = old['signal']
            res.setdefault('warnings', []).extend(old['signal'].get('notes', []))
        db.update('measurements', m['id'], dict(status=status, auto_class=res.get('auto_class'), p_cvd=res.get('p_cvd'),
                                                level=res.get('level'), result=json.dumps(res, ensure_ascii=False)))
        n += 1
    from . import notify
    notify.refresh_user(db, user)
    return n


def load_measurement(row):
    row = dict(row)
    row['features'] = json.loads(row['features'])
    row['result'] = json.loads(row['result']) if row.get('result') else {}
    return row


def local_to_utc_iso(local_str, tz):
    """'YYYY-MM-DDTHH:MM' theo múi giờ hiển thị → ISO UTC."""
    dt = datetime.strptime(local_str[:16], '%Y-%m-%dT%H:%M').replace(tzinfo=tz)
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
