"""Kiểm thử: sửa lỗi thiết bị, loại phiên tín hiệu kém khỏi dữ liệu, dọn dữ liệu cũ."""
import json
import os
import sys
import unittest
import warnings

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import ai_service                                           # noqa: E402
from app.db import Database, purge_bad_signal                         # noqa: E402
from ml import ppg_sim as P                                           # noqa: E402
from test_app import BAD, GOOD, Helpers                               # noqa: E402


class GlitchRepairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        warnings.filterwarnings('ignore')
        rng = np.random.default_rng(3)
        cls.cases = []
        for _ in range(4):
            p = P.make_person(rng)
            b = P.rr_series(p, rng, None)
            x, _, _ = P.ppg_signal(p, b, rng, False)
            raw = 50000 - 1600 * P.decimate_like_device(x, 10)
            cls.cases.append((raw, P.true_hrv(b)['RMSSD'], rng))

    def test_saturation_and_masked_values_become_missing(self):
        raw = self.cases[0][0].round()
        raw[[10, 20, 30]] = 65535
        raw[100:160:2] = 49152                                   # bội số 8192 xuất hiện dày bất thường
        y, info = P.repair_glitches(raw, 10)
        self.assertEqual(info['saturated'], 3)
        self.assertGreaterEqual(info['masked'], 30)
        self.assertTrue(np.isnan(y[[10, 20, 30, 100]]).all())

    def test_clean_signal_unchanged_and_spiky_signal_rescued(self):
        passed, errs = 0, []
        for raw, true_rmssd, rng in self.cases:
            clean = P.process_lowrate_robust(-raw, 10)
            self.assertEqual(clean['glitch_pct'], 0.0)
            self.assertLess(abs(clean['RMSSD'] - true_rmssd), 8)
            g = P.device_glitches(raw, rng, spike_frac=0.04, p3_amp=0, sat_frac=0, mask_frac=0)
            old = P.process_lowrate(-g, 10)
            new = P.process_lowrate_robust(-g, 10)
            self.assertLess(old['SQI'], 0.9)                     # trước đây: phải đo lại
            if new['SQI'] >= 0.9 and not ai_service.quality_issue(new):
                passed += 1
                self.assertGreater(new['glitch_pct'], 2)
                errs.append(abs(new['RMSSD'] - true_rmssd))
        self.assertGreaterEqual(passed, 3)
        # sai số sau khi sửa lỗi lớn hơn phiên sạch (kết quả có cảnh báo độ tin cậy) nhưng đa số vẫn nhỏ
        self.assertLess(float(np.median(errs)), 8)


class PurgeTest(Helpers):
    def test_purge_removes_retake_measurements_and_empty_patients(self):
        self.admin()
        uid = self.make_user('lan')
        db = Database(self.app.config['DATABASE_URL'])
        from app.services import ensure_patient
        bad_u, _ = ensure_patient(db, 'P900-1')
        for u, st in ((bad_u['id'], 'retake'), (uid, 'ok')):
            mid = db.insert('measurements', dict(user_id=u, measured_at='2026-11-20T00:00:00Z', source='gsheet', status=st,
                                                 session_id=f'S{u}', features=json.dumps(GOOD if st == 'ok' else BAD),
                                                 result='{}', created_at='2026-11-20T00:00:00Z'))
            db.insert('notifications', dict(created_at='2026-11-20T00:00:00Z', user_id=u, measurement_id=mid,
                                            session_id=f'S{u}', body='{}'))
        db.insert('sheet_sessions', dict(session_id=f'S{bad_u["id"]}', code='P900-1', state='retake', user_id=bad_u['id'],
                                         first_seen_at='x', last_change_at='x', updated_at='x'))
        db.commit()
        n_meas, n_users = purge_bad_signal(db)
        db.commit()
        self.assertEqual((n_meas, n_users), (1, 1))
        self.assertIsNone(db.one("SELECT id FROM users WHERE code = 'P900-1'"))
        self.assertEqual(db.scalar('SELECT COUNT(*) FROM measurements'), 1)
        self.assertEqual(db.scalar('SELECT COUNT(*) FROM notifications'), 1)
        self.assertEqual(db.one('SELECT state FROM sheet_sessions')['state'], 'rejected')
        db.close()


if __name__ == '__main__':
    unittest.main()
