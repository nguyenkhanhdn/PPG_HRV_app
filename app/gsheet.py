"""
Đồng bộ dữ liệu đo từ Google Sheet (sóng PPG thô 10 Hz – 4.200 mẫu/phiên 7 phút; 100 Hz vẫn đọc được).

Sheet chia sẻ "Bất kỳ ai có đường liên kết: Người xem". Cột: session_id, t_ms, phase, amplitude_AU [, measured_at].
Mã người bệnh là toàn bộ session_id. Hồ sơ được tạo trước khi kiểm tra tín hiệu.

Mỗi lượt đồng bộ (tự động mỗi 15 s, xem app/scheduler.py):
  1. Giành khóa đồng bộ (chỉ một tiến trình chạy tại một thời điểm).
  2. Đọc TÓM TẮT sheet: mỗi phiên × pha có bao nhiêu dòng, t_ms nhỏ/lớn nhất – qua truy vấn gviz (vài KB) thay vì tải
     cả sheet (có thể hàng chục MB). Nếu gviz lỗi, tải toàn bộ tab dạng CSV.
  3. Cập nhật trạng thái từng phiên (bảng sheet_sessions):
        waiting    đang đo / chưa đủ 3 pha
        imported   đã nhập và phân tích        rejected tín hiệu kém – loại khỏi dữ liệu (giữ hồ sơ, không tạo lần đo)
        abandoned  dừng giữa chừng quá lâu     error    lỗi xử lý (thử lại khi dữ liệu trên sheet thay đổi)
        ignored    lần đo đã bị xóa – không nhập lại   invalid  mã phiên không hợp lệ
  4. Phiên đủ 3 pha (pha đứng đủ 60 s, hoặc dữ liệu đứng yên ≥ 45 s và mỗi pha đủ tối thiểu) → tải dữ liệu của riêng
     phiên đó → phân tích 3 pha + kiểm tra chất lượng → phiên đạt: tạo người bệnh nếu chưa có → AI → lưu lần đo →
     tạo thông báo; phiên tín hiệu kém: loại (ghi trạng thái để không phân tích lại, trừ khi dữ liệu trên sheet đổi).
"""
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from ml import session as ppg_session
from . import sheet_snapshot
from ml.runtime import ModelUnavailable

from . import ai_service, notify, reference
from .db import now_iso
from . import intake
from .services import ValidationError, ensure_patient, natural_key, profile_gaps, record_measurement

DEFAULT_URL = 'https://docs.google.com/spreadsheets/d/1_mL-frUquclh8zYtxHhP0QLyix-7VFqhTEyrAGYlRas/edit?gid=1684950532'
MAX_BYTES = 200 * 1024 * 1024
TIME_COLS = ('measured_at', 'timestamp', 'datetime', 'thoi_gian', 'date')
SESSION_RE = re.compile(r'^[A-Za-z0-9_.-]{1,60}$')
_URL_RE = re.compile(r'^https://docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]{20,})(?:/|$)')

STABLE_SECONDS = 45          # dữ liệu không đổi chừng này giây → coi như thiết bị đã ghi xong
ABANDON_SECONDS = 600        # phiên chưa đủ 3 pha và không đổi 10 phút → "dừng giữa chừng"
MAX_IMPORTS_PER_RUN = 10     # giới hạn số phiên phân tích mỗi lượt để lượt đồng bộ không kéo dài
LEASE_SECONDS = 180
STATE_LABEL = dict(simulation='Tạo sẵn', waiting='Đang đo', imported='Đã nhập', rejected='Kiểm tra toàn phiên', retake='Kiểm tra toàn phiên',
                   abandoned='Dừng giữa chừng',
                   error='Lỗi', ignored='Bỏ qua (đã xóa)', invalid='Mã không hợp lệ')
PHASE_VI = dict(rest='nghỉ', deep='thở sâu', stand='đứng')


class SheetError(RuntimeError):
    pass


# ======================================================================= đường dẫn, tải dữ liệu
def parse_url(url):
    """URL Google Sheet → (spreadsheet_id, gid). Chỉ chấp nhận https://docs.google.com."""
    url = (url or '').strip()
    m = _URL_RE.match(url)
    if not m:
        raise SheetError('Đường dẫn phải có dạng https://docs.google.com/spreadsheets/d/<ID>/…')
    g = re.search(r'[#?&]gid=(\d+)', url)
    return m.group(1), (g.group(1) if g else '0')


def export_url(url):
    sid, gid = parse_url(url)
    return f'https://docs.google.com/spreadsheets/d/{sid}/export?format=csv&gid={gid}'


def gviz_url(url, query):
    sid, gid = parse_url(url)
    return (f'https://docs.google.com/spreadsheets/d/{sid}/gviz/tq?tqx=out:csv&headers=1&gid={gid}'
            f'&tq={urllib.parse.quote(query)}')


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers={'User-Agent': 'ppg-hrv-screening/1.1'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = r.headers.get('Content-Type', '')
            data = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SheetError('Google từ chối truy cập – hãy chia sẻ sheet ở chế độ "Bất kỳ ai có đường liên kết: Người xem".')
        if e.code == 404:
            raise SheetError('Không tìm thấy sheet hoặc tab (kiểm tra ID và gid trong đường dẫn).')
        if e.code == 429:
            raise SheetError('Google tạm giới hạn số lần truy cập (HTTP 429) – hệ thống sẽ thử lại chậm hơn.')
        raise SheetError(f'Google trả về lỗi HTTP {e.code}.')
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SheetError(f'Không kết nối được tới Google Sheets: {getattr(e, "reason", e)}')
    if len(data) > MAX_BYTES:
        raise SheetError('Sheet quá lớn (> 200 MB).')
    if 'text/html' in ctype or data.lstrip()[:15].lower().startswith((b'<!doctype html', b'<html')):
        raise SheetError('Sheet chưa được chia sẻ công khai (Google trả về trang đăng nhập).')
    return data


def fetch_csv(url, timeout=90):
    """Tải toàn bộ tab dạng CSV (giữ tên hàm cũ để tương thích)."""
    return http_get(export_url(url), timeout)


def to_number(series, integer=False):
    """
    Chuyển cột số dạng chữ sang số. Google có thể trả số theo định dạng hiển thị của sheet (vi-VN: 419.990 / 0,5).
    integer=True (t_ms, số đếm – luôn là số nguyên): nhóm 3 chữ số ngăn bởi . hoặc , được hiểu là dấu nghìn.
    """
    if integer:
        raw = series.astype(str).str.replace('\u00a0', '').str.replace(' ', '')
        grouped = raw.str.fullmatch(r'-?\d{1,3}([.,]\d{3})+')
        series = series.where(~grouped.fillna(False), raw.str.replace(r'[.,]', '', regex=True))
    s = pd.to_numeric(series, errors='coerce')
    bad = s.isna() & series.notna()
    if bad.any():
        raw = series[bad].astype(str).str.replace(' ', '').str.replace(' ', '')
        thousands = raw.str.fullmatch(r'-?\d{1,3}([.,]\d{3})+')
        fixed = np.where(thousands, raw.str.replace(r'[.,]', '', regex=True), raw.str.replace(',', '.'))
        s.loc[bad] = pd.to_numeric(pd.Series(fixed, index=raw.index), errors='coerce')
    return s


def _norm_cols(df):
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _require(cols):
    cols = [str(c).strip() for c in cols]
    amp = next((c for c in cols if c.lower().startswith(('amplitude', 'ppg', 'ir')) or c.lower() in ('x', 'value', 'red')), None)
    if 'session_id' not in cols or 't_ms' not in cols or amp is None:
        raise SheetError('Sheet thiếu cột bắt buộc. Cần: session_id, t_ms, phase, amplitude_AU. Hiện có: '
                         + ', '.join(cols[:12]))
    return amp


def read_table(data):
    try:
        df = _norm_cols(pd.read_csv(io.BytesIO(data), dtype={'session_id': str}))
    except Exception as e:
        raise SheetError(f'Không đọc được CSV từ sheet: {e}')
    amp = _require(df.columns)
    df = df.dropna(subset=['session_id'])
    df['session_id'] = df['session_id'].astype(str).str.strip()
    issued=df['session_id'].str.fullmatch(intake.RESERVED)
    df.loc[issued,'session_id']=df.loc[issued,'session_id'].str.upper()
    df['t_ms'] = to_number(df['t_ms'], integer=True)
    df[amp] = to_number(df[amp])
    return df[df['session_id'] != '']


def summarize(df):
    """Bảng dữ liệu đầy đủ → tóm tắt [session_id, phase, n, t_min, t_max]."""
    d = df.dropna(subset=['t_ms'])
    ph = d['phase'] if 'phase' in d.columns else pd.Series('', index=d.index)
    g = d.assign(phase=ph.fillna('').astype(str)).groupby(['session_id', 'phase'], sort=False)['t_ms']
    return g.agg(n='count', t_min='min', t_max='max').reset_index()


# ======================================================================= nguồn dữ liệu
class GvizSource:
    """Đọc qua Google Visualization API: tóm tắt bằng truy vấn GROUP BY, mỗi phiên tải riêng."""
    kind = 'gviz'

    def __init__(self, url, get=None):
        self.url, self.get = url, get or http_get
        self.letters = None

    def _q(self, query):
        return _norm_cols(pd.read_csv(io.BytesIO(self.get(gviz_url(self.url, query))), dtype=str))

    def _map(self):
        if self.letters is None:
            cols = list(self._q('select * limit 1').columns)
            amp = _require(cols)
            letter = lambda i: (chr(65 + i // 26 - 1) if i >= 26 else '') + chr(65 + i % 26)
            self.letters = {c: letter(i) for i, c in enumerate(cols)}
            self.amp = amp
            self.extra = [c for c in cols if c.lower() in TIME_COLS]
        return self.letters

    def summary(self):
        L = self._map()
        A, B = L['session_id'], L['t_ms']
        if 'phase' in L:
            C = L['phase']
            q = (f"select {A}, {C}, count({B}), min({B}), max({B}) where {A} is not null group by {A}, {C} "
                 f"format count({B}) '0', min({B}) '0', max({B}) '0'")
        else:
            q = (f"select {A}, count({B}), min({B}), max({B}) where {A} is not null group by {A} "
                 f"format count({B}) '0', min({B}) '0', max({B}) '0'")
        raw = self._q(q)
        if 'phase' not in L:
            raw.insert(1, 'phase', '')
        raw = raw.iloc[:, :5]
        raw.columns = ['session_id', 'phase', 'n', 't_min', 't_max']
        raw['session_id'] = raw['session_id'].astype(str).str.strip()
        raw['phase'] = raw['phase'].fillna('').astype(str)
        for c in ('n', 't_min', 't_max'):
            raw[c] = to_number(raw[c], integer=True)
        return raw[raw['session_id'].ne('') & raw['session_id'].ne('nan')]

    def session(self, sid):
        L = self._map()
        cols = ['session_id', 't_ms'] + (['phase'] if 'phase' in L else []) + [self.amp] + self.extra
        sel = ', '.join(L[c] for c in cols)
        df = self._q(f"select {sel} where {L['session_id']} = '{sid}' order by {L['t_ms']} format {L['t_ms']} '0'")
        df = df.iloc[:, :len(cols)]
        df.columns = cols
        df['t_ms'] = to_number(df['t_ms'], integer=True)
        df[self.amp] = to_number(df[self.amp])
        return df


class ExportSource:
    """Tải toàn bộ tab dạng CSV một lần (dự phòng khi gviz không dùng được)."""
    kind = 'export'

    def __init__(self, url=None, get=None, data=None):
        self.df = read_table(data if data is not None else (get or http_get)(export_url(url)))

    def summary(self):
        return summarize(self.df)

    def session(self, sid):
        return self.df[self.df['session_id'] == sid]


class FrameSource(ExportSource):
    """Nguồn dựng sẵn từ DataFrame – dùng trong kiểm thử và khi nhập tệp CSV cùng định dạng."""
    kind = 'frame'

    def __init__(self, df):
        self.df = read_table(df.to_csv(index=False).encode())


def open_source(url):
    # GROUP BY làm mất thứ tự các khối trùng mã và không phát hiện thay đổi biên độ.
    src = ExportSource(url)
    return src, src.summary(), 'Đã tải cả tab để đối chiếu nội dung và phát hiện mã lặp.'


def prepare_snapshot(src,db=None,save=False):
    if not hasattr(src,'df'):
        return src, {}, {}, {}
    from copy import copy
    snap = copy(src)
    snap.df, aliases, blocked = sheet_snapshot.split(src.df)
    if db is not None:
        known=json.loads(get_setting(db,'history_keys','{}'))
        mapping=sheet_snapshot.legacy_blocks(snap.df,aliases,blocked,known)
        if save and mapping!=known:
            set_setting(db,'history_keys',json.dumps(mapping))
    hashes = {k:sheet_snapshot.digest(g) for k,g in snap.df.groupby('session_id',sort=False)}
    return snap, aliases, blocked, hashes


from .sheet_display import pulse

def store_demo(db,src,sid,alias,info,phases,k,key,now):
    old = k or {}
    if old.get('measurement_id') or old.get('state') == 'ignored':
        return
    mapping = json.dumps(alias,ensure_ascii=False)
    if old.get('state')=='simulation' and old.get('sample_hash')==key and old.get('demo_source')==mapping and (
            not old.get('sqi_report') or 'indices_v1' in old['sqi_report']):
        return
    report = None
    msg = 'Chờ đủ 4.200 mẫu ở 10 Hz.'
    if info['n']==4200:
        try:
            frame=src.session(sid)
            t=frame.t_ms.to_numpy()
            if not np.array_equal(t, np.arange(4200)*100):
                raise ValueError('Mốc thời gian không đều hoặc trùng lặp.')
            features, meta=ppg_session.analyze(frame)
            if not meta.get('technical'):
                raise ValueError('Không đủ dữ liệu ở 10 Hz.')
            tech=dict(**meta['technical'], phases=meta['phases'], rest_hr=pulse(features), indices_v1=ai_service.clean_features(features)[0])
            report=json.dumps(tech,ensure_ascii=False,allow_nan=False)
            msg=tech['label']+phase_summary(meta)
        except (ValueError, IndexError, FloatingPointError) as exc:
            msg='Cần kiểm tra dữ liệu mẫu. '+str(exc)
    _upsert(db,sid,state='simulation',user_id=None,code=None,n_rows=info['n'],t_max=info['t_max'],
            first_seen_at=old.get('first_seen_at') or _iso(now),last_change_at=_iso(now),
            sample_hash=key,demo_source=mapping,phases=phases,sqi_report=report,detail=msg)


# ======================================================================= cài đặt & khóa
def get_setting(db, key, default=None):
    r = db.one('SELECT value FROM settings WHERE key = ?', [key])
    return r['value'] if r else default


def set_setting(db, key, value):
    if db.one('SELECT key FROM settings WHERE key = ?', [key]):
        db.execute('UPDATE settings SET value = ? WHERE key = ?', [value, key])
    else:
        db.execute('INSERT INTO settings (key, value) VALUES (?, ?)', [key, value])


def sheet_url(db):
    return get_setting(db, 'gsheet_url', DEFAULT_URL)


def acquire_lease(db, owner, ttl=LEASE_SECONDS, now=None):
    """Khóa đồng bộ dùng chung giữa các tiến trình (so-sánh-và-đổi trên bảng settings)."""
    now = now or time.time()
    key = 'lease:gsheet_sync'
    r = db.one('SELECT value FROM settings WHERE key = ?', [key])
    new = f'{owner}|{now + ttl:.0f}'
    if r is None:
        try:
            db.execute('INSERT INTO settings (key, value) VALUES (?, ?)', [key, new])
            db.commit()
            return True
        except Exception:
            db.rollback()
            return False
    holder, _, exp = r['value'].rpartition('|')
    if holder != owner and float(exp or 0) > now:
        return False
    cur = db.execute('UPDATE settings SET value = ? WHERE key = ? AND value = ?', [new, key, r['value']])
    db.commit()
    return cur.rowcount == 1


def release_lease(db, owner):
    key = 'lease:gsheet_sync'
    r = db.one('SELECT value FROM settings WHERE key = ?', [key])
    if r and r['value'].rpartition('|')[0] == owner:
        db.execute('UPDATE settings SET value = ? WHERE key = ? AND value = ?', [f'{owner}|0', key, r['value']])
        db.commit()


# ======================================================================= trạng thái phiên
PATIENT_MODES = {
    'session': 'Mỗi session_id là một người bệnh (P009-1, P009-2 là hai người bệnh khác nhau)',
    'prefix': 'Phần trước "-số" là mã người bệnh (P009-1, P009-2 là hai lần đo của người bệnh P009)',
}
DEFAULT_PATIENT_MODE = 'session'


def patient_mode(db):
    return 'session'


def patient_code(db, session_id, mode=None):
    """Mã người bệnh của một phiên theo cách ghép đang chọn."""
    if session_id.startswith('HIST-'):
        source=json.loads(get_setting(db,'history_keys','{}')).get(session_id)
        if source: return source.upper()
    run=intake.resolve(db,session_id)
    if run: return run['code']
    mode = mode or patient_mode(db)
    return session_id.strip().upper() if mode == 'session' else user_code_of(session_id)


def user_code_of(session_id):
    """P001-5 → P001; không có hậu tố số thì dùng cả chuỗi. Luôn viết hoa."""
    head, sep, tail = session_id.rpartition('-')
    return (head if sep and tail.isdigit() and head else session_id).upper()


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _ts(iso):
    return datetime.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).timestamp()


def phase_info(rows):
    """Các dòng tóm tắt của MỘT phiên → độ dài từng pha (giây)."""
    n = int(rows['n'].sum())
    t0 = float(rows['t_min'].min()) / 1000
    t_last = float(rows['t_max'].max()) / 1000
    step = (t_last - t0) / (n - 1) if n > 1 else 0.1        # 0,1 s ở 10 Hz (4.200 mẫu/phiên), 0,01 s ở 100 Hz
    step = min(max(step, 0.001), 1.0)
    t_end = t_last + step
    norm = {}
    for _, r in rows.iterrows():
        p = ppg_session._norm_phase(r['phase']) if r['phase'] else None
        if p:
            a = norm.setdefault(p, [np.inf, -np.inf])
            a[0], a[1] = min(a[0], r['t_min'] / 1000), max(a[1], r['t_max'] / 1000)
    info = dict(n=n, t_max=t_last * 1000, fs=round(1 / step, 1), has_phase=bool(norm), present=[p for p in ('rest', 'deep', 'stand') if p in norm])
    if not norm:      # không có cột phase → mốc mặc định 300 s / 60 s / 60 s
        total = t_end - t0
        info.update(rest=min(total, 300), deep=max(0, min(total - 300, 60)), stand=max(0, total - 360))
    else:
        t_db = norm['deep'][0] if 'deep' in norm else None
        t_st = norm['stand'][0] if 'stand' in norm else None
        info['rest'] = ((t_db if t_db is not None else t_end) - t0) if 'rest' in norm else 0
        info['deep'] = ((t_st if t_st is not None else t_end) - t_db) if t_db is not None else 0
        info['stand'] = (t_end - t_st) if t_st is not None else 0
    info['complete'] = len(info['present']) == 3 or not norm
    return info


def readiness(info, stable_for):
    """→ (sẵn sàng?, mô tả). Đủ 60 s đứng → nhập ngay; đủ tối thiểu và dữ liệu đứng yên → nhập."""
    full = info['complete'] and info['stand'] >= ppg_session.STD_STAND - 2
    minimal = (info['complete'] and info['rest'] >= ppg_session.MIN_REST and info['deep'] >= ppg_session.MIN_DEEP
               and info['stand'] >= ppg_session.MIN_STAND)
    if full or (minimal and stable_for >= STABLE_SECONDS):
        return True, ''
    cur = 'stand' if info['stand'] > 0 else 'deep' if info['deep'] > 0 else 'rest'
    secs = info[cur]
    std = {'rest': ppg_session.STD_REST, 'deep': ppg_session.STD_DEEP, 'stand': ppg_session.STD_STAND}[cur]
    return False, f'Pha {PHASE_VI[cur]}: {secs:.0f}/{std} s'


def _upsert(db, sid, **f):
    f['updated_at'] = now_iso()
    if db.one('SELECT session_id FROM sheet_sessions WHERE session_id = ?', [sid]):
        sets = ', '.join(f'{k} = ?' for k in f)
        db.execute(f'UPDATE sheet_sessions SET {sets} WHERE session_id = ?', [*f.values(), sid])
    else:
        db.execute(f'INSERT INTO sheet_sessions (session_id, {", ".join(f)}) VALUES (?{", ?" * len(f)})', [sid, *f.values()])


def _measured_at(df, fallback_iso, tz):
    for c in TIME_COLS:
        if c in df.columns and df[c].notna().any():
            t = pd.to_datetime(df[c].dropna().iloc[0], errors='coerce', dayfirst=True)
            if pd.notna(t):
                t = t.tz_localize(tz) if t.tzinfo is None else t
                return t.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return fallback_iso


from ml.phase_quality import summary as phase_summary


def import_session(db, src, sid, first_seen_iso, tz, specs):
    """Tải + phân tích + lưu một phiên. Trả về (state, detail, user_id, measurement_id, notification_id)."""
    data = src.session(sid)
    if data is None or len(data) == 0:
        raise ValidationError('Không đọc được dữ liệu của phiên')
    code = patient_code(db, sid)
    old = db.one('SELECT * FROM users WHERE upper(code) = upper(?)', [code])
    run=intake.resolve(db,sid)
    if run:
        old.update(json.loads(run['clinical']))
    h = (old['height_cm'] / 100) if old and old.get('height_cm') else None
    feats, info = ppg_session.analyze(data, height=h)
    if info.get('technical'):
        report = dict(**info['technical'], phases=info['phases'], rest_hr=pulse(feats),
                      indices_v1=ai_service.clean_features(feats)[0],
                      clinical=ai_service.clinical_from_user(old,int(_measured_at(data,first_seen_iso,tz)[:4])) if old else {},
                      measured_at=_measured_at(data,None,tz))
        db.execute('UPDATE sheet_sessions SET sqi_report=? WHERE session_id=?',
                   [json.dumps(report,ensure_ascii=False,allow_nan=False),sid])
    clean, _ = ai_service.clean_features(feats)
    issue = ai_service.quality_issue(clean)
    if issue:
        # tín hiệu kém → loại khỏi dữ liệu: giữ hồ sơ, không lưu lần đo, không thông báo
        phases = info.get('phases', {})
        if phases:
            issue = info['technical']['label'] + '. AI · ' + issue
        if feats.get('candidates'):
            issue += (f" Điểm nội bộ trước/sau lọc biên độ {feats['match_before']:.3f}/{feats['match_after']:.3f}"
                      f" · giảm điểm {feats['penalized']}/{feats['candidates']} đỉnh"
                      f" · bỏ {feats['rejected_pct']:.1f}% nhịp · {feats['n_nn']} khoảng nghỉ hợp lệ.")
        return 'rejected', issue + phase_summary(info), (old['id'] if old else None), None, None
    user, created = ensure_patient(db, code)
    if created:
        import_session.created = dict(code=user['code'], name=user['full_name'], session_id=sid)
    # "người bệnh mới": được tạo từ sheet và đây là lần đo đầu tiên của họ
    if run:
        user.update(json.loads(run['clinical']))
    first_meas = not db.one('SELECT id FROM measurements WHERE user_id = ? LIMIT 1', [user['id']])
    created = created or (user.get('origin') == 'gsheet' and first_meas)
    mid, status, res = record_measurement(db, user, feats, 'gsheet', _measured_at(data, first_seen_iso, tz),
                                          session_id=sid, extra=dict(signal=info))
    if mid is None:
        return 'rejected', res.get('error') or 'Tín hiệu không đủ chất lượng', user['id'], None, None
    nid = notify.create(db, user, mid, sid, clean, res.get('clinical') or ai_service.clinical_from_user(user, int(now_iso()[:4])),
                        status, res, specs, new_patient=created, missing=profile_gaps(user))
    detail = (res.get('level') or '') if status == 'ok' else (res.get('error') or 'Cần đo lại')
    if created:
        detail += f' · tạo mới {user["full_name"]}'
    return 'imported', detail + phase_summary(info), user['id'], mid, nid


# ======================================================================= một lượt đồng bộ
def sync(db, tz, source=None, now=None, owner='web', max_imports=MAX_IMPORTS_PER_RUN):
    """
    Một lượt đồng bộ. Trả về báo cáo dict(ok, busy, error, at, source, imported=[...], counts, note).
    source: nguồn dựng sẵn (kiểm thử); now: thời điểm hiện tại (giây epoch, kiểm thử).
    """
    t_start = time.time()
    import uuid
    owner = f'{owner}-{uuid.uuid4().hex}'
    now = now if now is not None else time.time()
    rep = dict(at=_iso(now), ok=True, busy=False, error=None, source=None, imported=[], counts={}, note=None, n_sessions=0)
    if not acquire_lease(db, owner, now=now):
        rep.update(busy=True)
        return rep
    try:
        try:
            if source is not None:
                src, summ = source, source.summary()
            else:
                src, summ, rep['note'] = open_source(sheet_url(db))
            from . import sheet_profiles
            profiles = sheet_profiles.extract(src.df) if hasattr(src,'df') else {}
            src, aliases, blocked, hashes = prepare_snapshot(src,db,True)
            from .registry import index_source
            index_source(db,src,tz,aliases,blocked)
            set_setting(db,'profile_snapshot',json.dumps(profiles,ensure_ascii=False))
            if hasattr(src, 'df'):
                summ=src.summary()
            rep['source'] = src.kind
        except SheetError as e:
            rep.update(ok=False, error=str(e))
            _save_status(db, rep, t_start)
            return rep

        known = {r['session_id']: r for r in db.query('SELECT * FROM sheet_sessions')}
        queue = []
        seen = set()
        groups = sorted(((str(s).strip(), g) for s, g in summ.groupby('session_id', sort=False)),
                        key=lambda t: natural_key(t[0]))          # xử lý theo thứ tự session_id (P001-1, P002-1, …)
        rep['new_patients'] = []
        for sid, rows in groups:
            sid = str(sid).strip()
            seen.add(sid)
            k = known.get(sid)
            if not SESSION_RE.match(sid):
                if not k:
                    _upsert(db, sid, code=None, n_rows=int(rows['n'].sum()), t_max=None, phases=None,
                            first_seen_at=_iso(now), last_change_at=_iso(now), state='invalid',
                            detail='Mã phiên chỉ gồm chữ không dấu, số, dấu . _ - (tối đa 60 ký tự)')
                continue
            info = phase_info(rows)
            phases = json.dumps({p: round(info[p], 1) for p in ('rest', 'deep', 'stand')})
            key = hashes.get(sid)
            if sid in aliases:
                store_demo(db,src,sid,aliases[sid],info,phases,k,key,now)
                continue
            if sid.upper().startswith('DO-') and not intake.resolve(db,sid) and not (k and k.get('measurement_id')):
                blocked[sid]='Mã lần đo chưa được cấp hoặc hồ sơ không còn hoạt động. Kiểm tra lại mã.'
            if sid in blocked:
                _upsert(db,sid,state='error',n_rows=info['n'],phases=phases,detail=blocked[sid],
                        first_seen_at=(k or {}).get('first_seen_at') or _iso(now),last_change_at=_iso(now),
                        sample_hash=None,sqi_report=None)
                continue
            changed = (k is None or k['n_rows'] != info['n'] or abs((k['t_max'] or 0) - info['t_max']) > 0.5
                       or (key and key != k.get('sample_hash'))
                       or (k['state'] in ('rejected','retake') and k.get('sqi_report')
                           and 'indices_v1' not in k['sqi_report']))
            if k is None:
                k = dict(state='waiting', first_seen_at=_iso(now), last_change_at=_iso(now), data_changed=0)
                _upsert(db, sid, sample_hash=key, code=patient_code(db, sid), n_rows=info['n'], t_max=info['t_max'], phases=phases,
                        first_seen_at=k['first_seen_at'], last_change_at=k['last_change_at'], state='waiting', detail='')
            elif changed:
                upd = dict(sample_hash=key, n_rows=info['n'], t_max=info['t_max'], phases=phases, last_change_at=_iso(now))
                if k['state'] == 'imported' or k.get('measurement_id'):
                    upd.update(data_changed=1,state='imported')
                    k['state']='imported'
                elif k['state'] in ('error', 'abandoned', 'waiting', 'rejected', 'retake'):
                    upd.update(state='waiting',sqi_report=None)
                    k['state'] = 'waiting'
                k['last_change_at'] = upd['last_change_at']
                _upsert(db, sid, **upd)
            # Tạo cả hồ sơ còn thiếu của những phiên cũ không thay đổi dữ liệu.
            if k['state'] == 'ignored':
                continue
            try:
                code = patient_code(db, sid)
                patient, created = ensure_patient(db, code)
                if code==sid.upper() and not blocked.get(sid):
                    sheet_profiles.sync_fields(db,patient,profiles.get(code,{}))
                if created:
                    rep['new_patients'].append(dict(code=code, name=patient['full_name'], session_id=sid))
                if k.get('measurement_id') and k.get('user_id') != patient['id']:
                    rep['note'] = 'Có lần đo cũ ghép theo mã khác. Giữ nguyên lịch sử để đối chiếu.'
                    continue
                if k.get('user_id') != patient['id'] or k.get('code') != code:
                    _upsert(db, sid, code=code, user_id=patient['id'])
            except ValidationError as exc:
                if not k.get('measurement_id'):
                    _upsert(db, sid, state='error', detail=str(exc))
                continue
            if k['state'] == 'error' and any(t in (k.get('detail') or '') for t in
                    ('__cinit__', 'scikit-learn', 'models.joblib', 'AI chưa sẵn sàng')):
                k['state'] = 'waiting'
                _upsert(db, sid, state='waiting')
            if k['state'] != 'waiting':
                continue
            stable_for = now - _ts(k['last_change_at'])
            ready, why = readiness(info, stable_for)
            if ready:
                queue.append((sid, k['first_seen_at']))
            elif stable_for >= ABANDON_SECONDS:
                have = ', '.join(PHASE_VI[p] for p in info['present']) or 'không rõ pha'
                _upsert(db, sid, state='abandoned', detail=f'Dừng giữa chừng: có pha {have}; {why}')
            else:
                _upsert(db, sid, detail=why)
        # phiên đang đo mà biến mất khỏi sheet
        for sid, k in known.items():
            if sid not in seen and k['state'] == 'waiting':
                _upsert(db, sid, state='abandoned', detail='Phiên không còn trên sheet')
        for row in db.query('SELECT session_id,on_sheet FROM sheet_sessions'):
            present=int(row['session_id'] in seen)
            if row['on_sheet'] != present:
                db.execute('UPDATE sheet_sessions SET on_sheet=? WHERE session_id=?',[present,row['session_id']])
        db.commit()
        rep['n_sessions'] = len(seen)

        specs = reference.current(db)
        for sid, first_seen in queue[:max_imports]:
            try:
                import_session.created = None
                state, detail, uid, mid, nid = import_session(db, src, sid, first_seen, tz, specs)
                if import_session.created:
                    rep['new_patients'].append(import_session.created)
                _upsert(db, sid, state=state, detail=detail, user_id=uid, measurement_id=mid, data_changed=0)
                db.commit()
                rep['imported'].append(dict(session_id=sid, state=state, measurement_id=mid, notification_id=nid))
            except ModelUnavailable as e:
                db.rollback()
                _upsert(db, sid, state='error', detail='AI chưa sẵn sàng. ' + str(e))
                db.commit()
                rep.update(ok=False,error=str(e))
                break
            except ppg_session.SessionError as e:
                db.rollback()
                _upsert(db, sid, state='waiting' if e.incomplete else 'error', detail=str(e))
                db.commit()
            except Exception as e:                 # một phiên hỏng không chặn các phiên khác
                db.rollback()
                msg = str(e) if isinstance(e, (ValidationError, SheetError)) else f'Lỗi xử lý: {e}'
                if 'UNIQUE' in msg.upper():        # tiến trình khác vừa nhập phiên này
                    continue
                _upsert(db, sid, state='error', detail=msg[:300])
                db.commit()
        if len(queue) > max_imports:
            rep['note'] = (rep['note'] or '') + f' Còn {len(queue) - max_imports} phiên chờ ở lượt sau.'
        for r in db.query('SELECT state, COUNT(*) AS n FROM sheet_sessions WHERE on_sheet=1 GROUP BY state'):
            rep['counts'][r['state']] = r['n']
        _save_status(db, rep, t_start)
        return rep
    finally:
        release_lease(db, owner)


def _save_status(db, rep, t_start):
    st = dict(at=rep['at'], ok=rep['ok'], error=rep['error'], source=rep['source'], note=rep['note'],
              n_sessions=rep['n_sessions'], n_imported=len(rep['imported']), seconds=round(time.time() - t_start, 2))
    set_setting(db, 'sync_status', json.dumps(st, ensure_ascii=False))
    db.commit()


def status(db):
    try:
        return json.loads(get_setting(db, 'sync_status') or 'null')
    except ValueError:
        return None


def auto_settings(db, default_interval):
    enabled = get_setting(db, 'auto_sync', '1') == '1'
    try:
        interval = max(10, int(get_setting(db, 'auto_sync_seconds', default_interval)))
    except ValueError:
        interval = default_interval
    return enabled, interval


def mark_ignored(db, session_id, detail):
    """Lần đo bị xóa → không nhập lại phiên này ở các lượt đồng bộ sau."""
    if not session_id:
        return
    if db.one('SELECT session_id FROM sheet_sessions WHERE session_id = ?', [session_id]):
        _upsert(db, session_id, state='ignored', detail=detail, measurement_id=None)
    else:
        _upsert(db, session_id, code=patient_code(db, session_id), first_seen_at=now_iso(), last_change_at=now_iso(),
                state='ignored', detail=detail)


def reprocess(db, session_id):
    """Phân tích lại một phiên: xóa lần đo cũ (nếu có), đưa phiên về hàng chờ."""
    db.execute('DELETE FROM measurements WHERE session_id = ?', [session_id])
    # đặt mốc "thay đổi lần cuối" về quá khứ để lượt đồng bộ kế tiếp nhập ngay nếu phiên đủ dữ liệu
    _upsert(db, session_id, state='waiting', detail='Chờ phân tích lại', measurement_id=None, data_changed=0,
            last_change_at=_iso(time.time() - STABLE_SECONDS - 1))


def regroup(db, mode):
    """
    Đổi cách ghép phiên → người bệnh và áp dụng lại cho dữ liệu đã nhập từ sheet:
      - mỗi lần đo từ sheet được chuyển sang người bệnh đúng theo cách ghép mới (tạo mới nếu chưa có);
      - người bệnh tự tạo từ sheet không còn lần đo nào sẽ bị xóa;
      - đánh số lại Người bệnh 1, 2, 3… theo thứ tự session_id.
    Trả về (số lần đo được chuyển, số người bệnh bị xóa, số người bệnh sau khi đánh số).
    """
    from .services import renumber_patients
    set_setting(db, 'patient_mode', mode)
    moved = 0
    for s in db.query('SELECT * FROM sheet_sessions WHERE code IS NOT NULL ORDER BY session_id'):
        code = patient_code(db, s['session_id'], mode)
        upd = {}
        if s['code'] != code:
            upd['code'] = code
        if s['state'] not in ('invalid', 'ignored', 'rejected', 'retake', 'waiting', 'abandoned', 'error'):
            try:
                u, _ = ensure_patient(db, code)
            except ValidationError as e:
                _upsert(db, s['session_id'], state='error', detail=str(e))
                continue
            upd['user_id'] = u['id']
            for m in db.query('SELECT id, user_id FROM measurements WHERE session_id = ?', [s['session_id']]):
                if m['user_id'] != u['id']:
                    db.execute('UPDATE measurements SET user_id = ? WHERE id = ?', [u['id'], m['id']])
                    db.execute('UPDATE notifications SET user_id = ? WHERE measurement_id = ?', [u['id'], m['id']])
                    moved += 1
        if upd:
            _upsert(db, s['session_id'], **upd)
    empty = db.query("""SELECT u.id FROM users u WHERE u.role = 'user' AND u.origin = 'gsheet'
                        AND NOT EXISTS (SELECT 1 FROM measurements m WHERE m.user_id = u.id)
                        AND NOT EXISTS (SELECT 1 FROM sheet_sessions s WHERE s.user_id = u.id AND s.state = 'waiting'
                                        AND upper(s.code) = upper(u.code))""")
    for u in empty:
        db.execute('DELETE FROM notifications WHERE user_id = ?', [u['id']])
        db.execute('DELETE FROM users WHERE id = ?', [u['id']])
    n = renumber_patients(db)
    db.commit()
    return moved, len(empty), n
