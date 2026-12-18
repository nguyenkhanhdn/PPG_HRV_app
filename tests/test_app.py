"""Kiểm thử tự động:  python -m unittest discover -s tests -v"""
import io
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import numpy as np                                # noqa: E402
import pandas as pd                               # noqa: E402

from app import ai_service, create_app, gsheet, trends   # noqa: E402
from ml import ppg_sim, session as ppg_session    # noqa: E402
from app.db import Database                      # noqa: E402

XLSX = os.path.join(ROOT, 'data', 'Du_lieu_mau_nghiem_phap.xlsx')
GOOD = dict(SQI=0.97, meanNN=850, SDNN=45, RMSSD=42, pNN50=20, lnLF=6.2, lnHF=6.1, LF_HF=1.1, SD1=30, SD2=56,
            EI_diff=22, EI_ratio=1.35, r30_15=1.3, dHR_stand=24, dT_ms=250, RI=0.6, b_a=-1.0)
BAD = dict(SQI=0.96, meanNN=720, SDNN=9, RMSSD=7, pNN50=0, lnLF=2.5, lnHF=1.9, LF_HF=1.8, SD1=5, SD2=12,
           EI_diff=3, EI_ratio=1.04, r30_15=1.0, dHR_stand=8, dT_ms=150, RI=0.8, b_a=-0.8)
YOUNG = dict(birth_year=1994, male=0, height_cm=160, weight_kg=52, sbp=110, dm=0, htn=0)
OLD = dict(birth_year=1956, male=1, height_cm=165, weight_kg=75, sbp=165, dm=1, htn=1)


def sim_signal(rng, A=0.15, age=45):
    """Một phiên PPG tạo sẵn 420 s, 100 Hz (đúng chiều, đơn vị tùy ý)."""
    p = dict(age=age, male=True, A=A, SI=7.5, height=1.65)
    beats = ppg_sim.rr_series(p, rng)
    x, _, _ = ppg_sim.ppg_signal(p, beats, rng)
    return x, p


def sheet_rows(session_id, x, rng, invert=False, dropout=0.0, fs=10):
    """
    Dựng các dòng giống tab PPG_10Hz của Google Sheet từ sóng tạo sẵn 100 Hz: ghi lại ở fs (mặc định 10 Hz →
    4.200 dòng/phiên 7 phút), số nguyên có nền dương, có thể ngược chiều và rớt mẫu (0).
    """
    xs = ppg_sim.decimate_like_device(x, fs) if fs < ppg_sim.FS else x
    step = int(round(1000 / fs))
    t = np.arange(len(xs)) * step
    amp = np.round((-xs if invert else xs) * 4000 + 60000).astype(int)
    if dropout:
        amp[rng.random(len(xs)) < dropout] = 0
    phase = np.where(t < 300000, 'rest', np.where(t < 360000, 'deep_breathing', 'standing'))
    return pd.DataFrame(dict(session_id=session_id, t_ms=t, phase=phase, amplitude_AU=amp))


class Helpers(unittest.TestCase):
    """Khởi tạo ứng dụng tạm + tiện ích đăng nhập/tạo người dùng (không chứa kiểm thử)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(dict(DATABASE_URL='sqlite:///' + os.path.join(self.tmp.name, 't.db'), TESTING=True,
                                   SECRET_KEY='test', ADMIN_PASSWORD='Admin@12345'))
        self.c = self.app.test_client()
        self._open, self._get = gsheet.open_source, gsheet.http_get

    def tearDown(self):
        gsheet.open_source = self._open
        gsheet.http_get = self._get
        self.tmp.cleanup()

    # ---------- tiện ích
    def csrf(self, c=None):
        c = c or self.c
        c.get('/login')
        with c.session_transaction() as s:
            return s['csrf']

    def post(self, url, data=None, c=None, **kw):
        c = c or self.c
        match=re.fullmatch(r'/users/(\d+)/measurements/new',url)
        if match:
            db=self.db()
            code=db.scalar('SELECT code FROM users WHERE id=?',[int(match[1])])
            db.close()
            data=dict(data or {},patient_code=code)
            lookup=self.post('/do-moi',{'code':code},c=c)
            if lookup.status_code==200:
                with c.session_transaction() as sess: nonce=sess['intake'][2]
                self.post('/do-moi',dict(step='save',code=code,nonce=nonce,source='manual'),c=c)
        return c.post(url, data={**(data or {}), 'csrf_token': self.csrf(c)}, **kw)

    def login(self, username, password, c=None):
        return self.post('/login', dict(username=username, password=password), c=c)

    def admin(self):
        self.login('admin', 'Admin@12345')
        self.post('/change-password', dict(old='Admin@12345', new='NewAdmin#2026', again='NewAdmin#2026'))

    def make_user(self, username, role='user', **profile):
        r = self.post('/admin/users/new', dict(username=username, password='Temp#12345', role=role, **profile))
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:300])
        return int(r.headers['Location'].rstrip('/').split('/')[-1])

    def client_for(self, username):
        c = self.app.test_client()
        self.login(username, 'Temp#12345', c)
        self.post('/change-password', dict(old='Temp#12345', new='User#123456', again='User#123456'), c=c)
        return c

    def db(self):
        return Database(self.app.config['DATABASE_URL'])

    def patch_sheet(self, df):
        """Thay việc tải Google Sheet bằng một bảng dựng sẵn (môi trường kiểm thử không có mạng)."""
        def fake(url):
            src = gsheet.FrameSource(df)
            return src, src.summary(), None
        gsheet.open_source = fake


class AppTest(Helpers):
    # ---------- xác thực và phân quyền
    def test_login_required_and_forced_password_change(self):
        self.assertEqual(self.c.get('/').status_code, 302)
        self.assertIn('/login', self.c.get('/').headers['Location'])
        self.assertEqual(self.login('admin', 'sai-mat-khau').status_code, 200)
        self.assertEqual(self.login('admin', 'Admin@12345').status_code, 302)
        self.assertIn('/change-password', self.c.get('/staff/').headers['Location'])
        self.post('/change-password', dict(old='Admin@12345', new='NewAdmin#2026', again='NewAdmin#2026'))
        self.assertEqual(self.c.get('/staff/').status_code, 200)

    def test_csrf_rejected(self):
        self.assertEqual(self.c.post('/login', data=dict(username='admin', password='Admin@12345')).status_code, 400)

    def test_lockout_after_repeated_failures(self):
        for _ in range(5):
            self.login('admin', 'x')
        self.assertEqual(self.login('admin', 'Admin@12345').status_code, 429)

    def test_roles(self):
        self.admin()
        u1, u2 = self.make_user('lan', **YOUNG), self.make_user('hung', **OLD)
        self.make_user('yte', role='staff')
        c1 = self.client_for('lan')
        self.assertEqual(c1.get(f'/users/{u1}').status_code, 200)
        self.assertEqual(c1.get(f'/users/{u2}').status_code, 403)          # không xem được người khác
        self.assertEqual(c1.get('/admin/users').status_code, 403)
        self.assertEqual(c1.get('/staff/').status_code, 403)
        cs = self.client_for('yte')
        self.assertEqual(cs.get('/staff/').status_code, 200)
        self.assertEqual(cs.get(f'/users/{u2}').status_code, 200)          # nhân viên y tế xem được
        self.assertEqual(cs.get('/admin/users').status_code, 403)          # nhưng không quản trị người dùng
        # khóa tài khoản → phiên đang mở mất hiệu lực
        self.post(f'/admin/users/{u1}', dict(action='save', role='user', is_active='0', code='BN-0002', **YOUNG))
        self.assertEqual(c1.get(f'/users/{u1}').status_code, 302)

    def test_admin_cannot_remove_last_admin(self):
        self.admin()
        db = self.db()
        aid = db.scalar("SELECT id FROM users WHERE username = 'admin'")
        db.close()
        self.post(f'/admin/users/{aid}', dict(action='save', role='user', is_active='1', code='BN-0001'))
        self.post(f'/admin/users/{aid}', dict(action='delete'))
        db = self.db()
        self.assertEqual(db.scalar("SELECT role FROM users WHERE username = 'admin'"), 'admin')
        db.close()

    def test_duplicate_username_rejected(self):
        self.admin()
        self.make_user('lan')
        r = self.post('/admin/users/new', dict(username='LAN', password='Temp#12345', role='user'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('đã tồn tại', r.get_data(as_text=True))

    # ---------- đo, AI, khuyến nghị
    def test_manual_measurement_levels(self):
        self.admin()
        u1, u2 = self.make_user('lan', **YOUNG), self.make_user('hung', **OLD)
        r = self.post(f'/users/{u1}/measurements/new', dict(mode='manual', **{k: str(v) for k, v in GOOD.items()}))
        page = self.c.get(r.headers['Location']).get_data(as_text=True)
        self.assertIn('BÌNH THƯỜNG', page)
        r = self.post(f'/users/{u2}/measurements/new', dict(mode='manual', **{k: str(v).replace('.', ',') for k, v in BAD.items()}))
        page = self.c.get(r.headers['Location']).get_data(as_text=True)
        self.assertIn('CẦN KHÁM', page)
        self.assertIn('Rối loạn rõ', page)
        self.assertIn('thấp so với tuổi', page)
        self.assertIn('CẦN KHÁM', self.c.get('/staff/').get_data(as_text=True))

    def test_low_sqi_is_not_stored(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        r = self.post(f'/users/{u}/measurements/new', dict(mode='manual', **{k: str(v) for k, v in {**GOOD, 'SQI': 0.82}.items()}))
        self.assertEqual(r.status_code, 200)                       # ở lại trang nhập, báo lỗi
        self.assertIn('Không lưu', r.get_data(as_text=True))
        db = self.db()
        self.assertIsNone(db.one('SELECT id FROM measurements'))
        db.close()

    def test_af_flag_forces_referral(self):
        st, res = ai_service.analyze(ai_service.clean_features({**GOOD, 'AF_flag': True})[0],
                                     ai_service.clinical_from_user(YOUNG, 2026))
        self.assertEqual((st, res['level']), ('ok', 'CẦN KHÁM'))
        self.assertTrue(any('rung nhĩ' in n for n in res['notes']))

    def test_out_of_distribution_value_is_clipped(self):
        clin = ai_service.clinical_from_user(YOUNG, 2026)
        base = ai_service.analyze(ai_service.clean_features(GOOD)[0], clin)[1]
        odd = ai_service.analyze(ai_service.clean_features({**GOOD, 'b_a': 2.0})[0], clin)[1]
        self.assertLess(abs(odd['p_cvd'] - base['p_cvd']), 0.3)      # không ngoại suy vô hạn
        self.assertEqual(odd['level'], base['level'])
        self.assertTrue(any('ngoài phạm vi dữ liệu huấn luyện' in w for w in odd['warnings']))

    def test_missing_profile_uses_lite_model_and_warns(self):
        st, res = ai_service.analyze(ai_service.clean_features(GOOD)[0], ai_service.clinical_from_user(dict(birth_year=1990), 2026))
        self.assertIn('rút gọn', res['model_A'])
        self.assertTrue(any('Hồ sơ lâm sàng chưa đầy đủ' in w for w in res['warnings']))

    def test_out_of_range_and_empty_rejected(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        r = self.post(f'/users/{u}/measurements/new', dict(mode='manual', RMSSD='99999', SDNN='abc'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('không đủ dữ liệu', r.get_data(as_text=True))

    def test_profile_update_reanalyzes(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        self.post(f'/users/{u}/measurements/new', dict(mode='manual', **{k: str(v) for k, v in GOOD.items()}))
        db = self.db()
        p0 = db.scalar('SELECT p_cvd FROM measurements')
        db.close()
        self.post(f'/users/{u}/profile', {k: str(v) for k, v in OLD.items()})
        db = self.db()
        p1 = db.scalar('SELECT p_cvd FROM measurements')
        db.close()
        self.assertGreater(p1, p0 + 0.1)

    @unittest.skipUnless(os.path.exists(XLSX), 'thiếu tệp dữ liệu mẫu')
    def test_upload_sample_xlsx_session(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        with open(XLSX, 'rb') as fh:
            data = fh.read()
        r = self.post(f'/users/{u}/measurements/new', dict(mode='upload', session_id='SIM-004-1',
                                                           file=(io.BytesIO(data), 'mau.xlsx')), content_type='multipart/form-data')
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:500])
        db = self.db()
        m = db.one('SELECT * FROM measurements')
        db.close()
        f = json.loads(m['features'])
        self.assertAlmostEqual(f['RMSSD'], 41.76, delta=1.5)      # khớp sheet Features của bộ mẫu
        self.assertAlmostEqual(f['r30_15'], 970 / 730, delta=0.03)
        self.assertEqual(m['status'], 'ok')

    # ---------- Google Sheet: sóng PPG thô 3 pha
    def test_sheet_url(self):
        self.assertEqual(gsheet.export_url(gsheet.DEFAULT_URL),
                         'https://docs.google.com/spreadsheets/d/1_mL-frUquclh8zYtxHhP0QLyix-7VFqhTEyrAGYlRas/export?format=csv&gid=1684950532')
        for bad in ('http://docs.google.com/spreadsheets/d/' + 'x' * 30, 'https://evil.example/spreadsheets/d/' + 'x' * 30,
                    'https://docs.google.com.evil.example/spreadsheets/d/' + 'x' * 30, 'file:///etc/passwd', ''):
            with self.assertRaises(gsheet.SheetError):
                gsheet.parse_url(bad)
        self.assertEqual(gsheet.user_code_of('P001-5'), 'P001')
        self.assertEqual(gsheet.user_code_of('p001-5'), 'P001')
        self.assertEqual(gsheet.user_code_of('BN-0007-12'), 'BN-0007')
        self.assertEqual(gsheet.user_code_of('ABC'), 'ABC')

    def test_raw_sensor_signal_matches_clean_processing(self):
        """Sóng thô kiểu cảm biến (số nguyên, có nền, NGƯỢC chiều, rớt mẫu về 0) phải cho đặc trưng như sóng sạch."""
        rng = np.random.default_rng(7)
        x, _ = sim_signal(rng, A=0.2)
        ref = ppg_sim.process_lowrate(ppg_sim.decimate_like_device(x), 10)
        df = sheet_rows('P001-1', x, rng, invert=True, dropout=0.02)
        self.assertEqual(len(df), 4200)                               # 7 phút × 10 Hz
        f, info = ppg_session.analyze(df)
        self.assertEqual((info['fs'], info['n_samples']), (10.0, 4200))
        self.assertTrue(info['inverted'])
        self.assertGreater(info['dropout_pct'], 1)
        self.assertEqual((info['rest_s'], info['deep_s'], info['stand_s']), (300.0, 60.0, 60.0))
        self.assertAlmostEqual(f['RMSSD'], ref['RMSSD'], delta=3)
        self.assertAlmostEqual(f['EI_diff'], ref['EI_diff'], delta=1.5)
        self.assertAlmostEqual(f['r30_15'], ref['r30_15'], delta=0.03)
        self.assertAlmostEqual(f['dT_ms'], ref['dT_ms'], delta=20)
        self.assertGreaterEqual(f['SQI'], 0.9)

    def test_10hz_matches_true_hrv(self):
        """4.200 mẫu/phiên (10 Hz): HRV so với nhịp tim thật đạt tiêu chí của đề tài (lệch ≤ 5 ms, r ≥ 0,95)."""
        rng = np.random.default_rng(21)
        est, true = [], []
        for _ in range(12):
            p = ppg_sim.make_person(rng)
            b = ppg_sim.rr_series(p, rng)
            x, _, _ = ppg_sim.ppg_signal(p, b, rng)
            f, _ = ppg_session.analyze(sheet_rows('X-1', x, rng, dropout=0.01))
            est.append(f['RMSSD'])
            true.append(ppg_sim.true_hrv(b)['RMSSD'])
        est, true = np.array(est), np.array(true)
        self.assertLess(abs(np.mean(est - true)), 5)
        self.assertGreater(np.corrcoef(est, true)[0, 1], 0.95)

    def test_100hz_still_supported(self):
        rng = np.random.default_rng(5)
        x, _ = sim_signal(rng, A=0.1)
        f, info = ppg_session.analyze(sheet_rows('P001-1', x, rng, fs=100))
        self.assertEqual((info['fs'], info['n_samples']), (100.0, 42000))
        self.assertAlmostEqual(f['RMSSD'], ppg_sim.process(x)['RMSSD'], delta=1)

    def test_phase_markers_drive_the_analysis(self):
        """Mốc chuyển pha lấy từ cột phase: pha nghỉ 240 s (không phải 300 s) vẫn tính đúng E–I và 30:15."""
        rng = np.random.default_rng(11)
        x, _ = sim_signal(rng, A=0.1)
        ref = ppg_sim.process_lowrate(ppg_sim.decimate_like_device(x), 10)
        df = sheet_rows('P001-1', x[6000:], rng)                    # bỏ 60 s đầu → nghỉ 240 s
        df['phase'] = np.where(df.t_ms < 240000, 'rest', np.where(df.t_ms < 300000, 'deep_breathing', 'standing'))
        f, info = ppg_session.analyze(df)
        self.assertEqual(info['rest_s'], 240.0)
        self.assertAlmostEqual(f['EI_diff'], ref['EI_diff'], delta=1.0)
        self.assertAlmostEqual(f['r30_15'], ref['r30_15'], delta=0.02)
        self.assertTrue(any('Pha nghỉ chỉ dài 240 s' in n for n in info['notes']))

    def test_noisy_beats_are_rejected(self):
        rng = np.random.default_rng(3)
        p = dict(age=45, male=True, A=0.15, SI=7.5, height=1.65)
        beats = ppg_sim.rr_series(p, rng)
        clean, _, _ = ppg_sim.ppg_signal(p, beats, rng, artifact=False)
        noisy = clean.copy()
        noisy[9000:9600] += rng.normal(0, 0.8, 600) + 1.5 * np.sin(2 * np.pi * 1.7 * np.arange(600) / 100)   # 6 s cử động
        fc, fn = ppg_sim.process(clean), ppg_sim.process(noisy)
        self.assertGreater(fn['rejected_pct'], 0.5)
        self.assertAlmostEqual(fn['RMSSD'], fc['RMSSD'], delta=2.5)      # nhịp nhiễu không làm sai HRV
        lc = ppg_sim.process_lowrate(ppg_sim.decimate_like_device(clean), 10)   # tương tự ở 10 Hz
        ln = ppg_sim.process_lowrate(ppg_sim.decimate_like_device(noisy), 10)
        self.assertGreater(ln['rejected_pct'], 0.5)
        self.assertAlmostEqual(ln['RMSSD'], lc['RMSSD'], delta=2.5)

    # ---------- API thiết bị
    def test_device_api(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        db = self.db()
        row = db.one('SELECT code, device_token FROM users WHERE id = ?', [u])
        db.close()
        api = self.app.test_client()
        self.assertEqual(api.post('/api/v1/measurements', json=GOOD).status_code, 401)
        self.assertEqual(api.post('/api/v1/measurements', json=GOOD, headers={'Authorization': 'Bearer sai'}).status_code, 401)
        h = {'Authorization': 'Bearer ' + row['device_token']}
        self.assertEqual(api.post('/api/v1/measurements', json={**GOOD, 'id': 'BN-9999'}, headers=h).status_code, 403)
        self.assertEqual(api.post('/api/v1/measurements', json={'SQI': 0.95}, headers=h).status_code, 422)
        r = api.post('/api/v1/measurements', json={**GOOD, 'id': row['code']}, headers=h)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json['level'], 'BÌNH THƯỜNG')
        self.assertEqual(len(r.json['p_auto']), 3)
        r = api.post('/api/v1/measurements', json={**GOOD, 'SQI': 0.5}, headers=h)
        self.assertEqual((r.status_code, r.json['status'], r.json['saved']), (422, 'retake', False))
        self.assertEqual(len(api.get('/api/v1/measurements', headers=h).json['measurements']), 1)
        # đổi mã thiết bị → mã cũ hết hiệu lực
        self.post(f'/users/{u}/profile', dict(action='new_token'))
        self.assertEqual(api.post('/api/v1/measurements', json=GOOD, headers=h).status_code, 401)

    # ---------- xu hướng
    def test_trend_forecast(self):
        ms = [dict(status='ok', measured_at=f'2026-{mth:02d}-01T08:00:00Z', p_cvd=p, features=dict(RMSSD=r, meanNN=800))
              for mth, p, r in ((5, .22, 40), (6, .27, 36), (7, .33, 31), (8, .38, 27), (9, .44, 22))]
        t = trends.analyze(ms)
        self.assertTrue(t['enough'])
        it = {i['key']: i for i in t['items']}
        self.assertEqual(it['RMSSD']['trend'], 'worse')
        self.assertLess(it['RMSSD']['forecast'], 22)
        self.assertTrue(any('vượt ngưỡng 50%' in a['text'] for a in t['alerts']))
        self.assertEqual(it['HR']['trend'], 'stable')
        self.assertFalse(trends.analyze(ms[:2])['enough'])

    def test_pages_render(self):
        self.admin()
        u = self.make_user('lan', **YOUNG)
        for i, f in enumerate((GOOD, {**GOOD, 'RMSSD': 35}, BAD)):
            self.post(f'/users/{u}/measurements/new', dict(mode='manual', measured_at=f'2026-0{i + 3}-10T08:00',
                                                           **{k: str(v) for k, v in f.items()}))
        for url in (f'/users/{u}', f'/users/{u}/measurements', f'/users/{u}/measurements/new', f'/users/{u}/profile', '/profile',
                    '/staff/', '/staff/?level=CẦN KHÁM&q=bn', '/admin/gsheet', '/admin/users', '/admin/users?q=lan&role=user', '/admin/users/new',
                    f'/admin/users/{u}', '/admin/models', '/admin/audit', '/measurements/1', '/change-password'):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 200, url)
        csv_ = self.c.get(f'/users/{u}/measurements.csv').get_data(as_text=True)
        self.assertEqual(len(csv_.strip().splitlines()), 4)
        self.assertEqual(self.c.get('/khong-co').status_code, 404)
        self.assertTrue(re.search(r'window\.TREND = \[', self.c.get(f'/users/{u}').get_data(as_text=True)))


if __name__ == '__main__':
    unittest.main()
