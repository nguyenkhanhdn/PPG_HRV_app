"""Kiểm thử ngưỡng theo tuổi và mục bổ sung tuổi người bệnh."""
import json
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import reference                                           # noqa: E402
from app.services import ValidationError, birth_year_from           # noqa: E402
from test_sync import NOW, SyncBase, frame_source, sheet_rows       # noqa: E402

YEAR = datetime.now().year


def row(ev, key):
    return next(r for r in ev['items'] if r['key'] == key)


class AgeThresholdTest(unittest.TestCase):
    def test_age_cuts(self):
        cuts = lambda key, age: reference.age_cuts(key, age)[0]
        self.assertEqual((cuts('RMSSD', 30)['norm_lo'], cuts('RMSSD', 30)['norm_hi']), (14, 75))   # 3 nhóm tuổi
        self.assertEqual((cuts('RMSSD', 50)['norm_lo'], cuts('RMSSD', 50)['norm_hi']), (9, 45))
        self.assertEqual((cuts('RMSSD', 80)['norm_lo'], cuts('RMSSD', 80)['norm_hi']), (7, 40))
        self.assertEqual((cuts('SDNN', 20)['norm_lo'], cuts('SDNN', 20)['norm_hi']), (23, 84))
        nu = reference.age_cuts('RMSSD', 30, 0)[0]                                                 # theo giới
        self.assertEqual((nu['norm_lo'], nu['norm_hi']), (15, 78))
        self.assertEqual(reference.age_cuts('RMSSD', 30, 1)[1], 'nhóm 18–44 tuổi, nam')
        self.assertEqual([reference.age_group(a) for a in (18, 44, 45, 64, 65, 90)], [0, 0, 1, 1, 2, 2])
        self.assertEqual([cuts('EI_diff', a)['norm_lo'] for a in (20, 44, 45, 64, 70)], [18, 18, 13, 13, 11])
        self.assertEqual((cuts('dHR_stand', 16)['high_cut'], cuts('dHR_stand', 40)['high_cut']), (40, 30))
        self.assertIsNone(reference.age_cuts('HR', 50))                                         # không phụ thuộc tuổi
        for age in range(10, 111):                 # mốc luôn tăng dần
            for key in reference.AGE_KEYS:
                reference.validate_cuts(cuts(key, age), key)

    def test_same_value_different_conclusion_by_age(self):
        f = dict(meanNN=850, RMSSD=12, SDNN=30, EI_diff=12, dHR_stand=35, r30_15=1.2)
        young = reference.evaluate(f, dict(age=28))
        old = reference.evaluate(f, dict(age=70))
        none = reference.evaluate(f, {})
        self.assertEqual([row(young, 'RMSSD')['status'], row(old, 'RMSSD')['status'], row(none, 'RMSSD')['status']],
                         ['low', 'normal', 'low'])
        self.assertEqual([row(young, 'EI_diff')['status'], row(old, 'EI_diff')['status'], row(none, 'EI_diff')['status']],
                         ['low', 'normal', 'low'])
        self.assertEqual(row(young, 'RMSSD')['standard'], '14 – 75')
        self.assertEqual(row(old, 'RMSSD')['standard'], '7 – 40')
        self.assertEqual(row(old, 'EI_diff')['standard'], '≥ 11')
        self.assertEqual(row(none, 'RMSSD')['standard'], '19 – 75')
        self.assertEqual(row(old, 'RMSSD')['basis'], 'theo tuổi: nhóm ≥ 65 tuổi')
        self.assertEqual(row(reference.evaluate(f, dict(age=70, male=0)), 'RMSSD')['standard'], '6 – 41')   # nữ
        self.assertEqual(young['age_group'], 'Thanh niên')
        self.assertTrue(row(none, 'RMSSD')['age_missing'])
        self.assertEqual(row(old, 'HR')['basis'], '')                          # chỉ số không theo tuổi
        self.assertEqual(row(old, 'dHR_stand')['status'], 'high')
        self.assertEqual(row(reference.evaluate(f, dict(age=16)), 'dHR_stand')['status'], 'normal')   # 12–19: < 40
        self.assertEqual((old['age'], none['age']), (70, None))
        self.assertIn('Chưa có tuổi', none['age_note'])
        self.assertIn('Dưới 18 tuổi', reference.evaluate(f, dict(age=16))['age_note'])

    def test_admin_override_applies_to_all_ages(self):
        specs = reference.current()
        specs['RMSSD'].update(norm_lo=20, norm_hi=60, overridden=True)
        ev = reference.evaluate(dict(RMSSD=15), dict(age=70), specs)
        self.assertEqual((row(ev, 'RMSSD')['standard'], row(ev, 'RMSSD')['status']), ('20 – 60', 'low'))

    def test_birth_year_from_age(self):
        self.assertEqual(birth_year_from(52, None, 2026), 1974)
        self.assertEqual(birth_year_from(52, 1973, 2026), 1973)           # đã qua sinh nhật năm nay: vẫn khớp
        self.assertEqual(birth_year_from(None, 1960, 2026), 1960)
        with self.assertRaises(ValidationError):
            birth_year_from(30, 1960, 2026)


class AgeFlowTest(SyncBase):
    def test_add_age_reevaluates_measurements_and_notifications(self):
        self.admin()
        self.sync(frame_source(sheet_rows('P020-1', self.bad, self.rng)))
        u = self.q("SELECT * FROM users WHERE code = 'P020-1'")[0]
        self.assertIsNone(u['birth_year'])
        n = self.q('SELECT * FROM notifications')[0]
        body = json.loads(n['body'])
        self.assertIsNone(body['age'])
        self.assertTrue(all(r['basis'] != 'theo tuổi: nhóm ≥ 65 tuổi' for r in body['rows']))
        home = self.c.get('/staff/').get_data(as_text=True)
        self.assertIn('Chưa có tuổi – ngưỡng chung', home)

        page = self.c.get('/nguoi-benh/?loc=thieu_tuoi').get_data(as_text=True)
        self.assertIn('P020-1', page)
        self.assertIn(f'/nguoi-benh/{u["id"]}/thong-tin', page)
        r = self.post(f'/nguoi-benh/{u["id"]}/tuoi', dict(age='70', next='/nguoi-benh/'))
        self.assertEqual(r.status_code, 302)
        u = self.q("SELECT * FROM users WHERE code = 'P020-1'")[0]
        self.assertEqual(u['birth_year'], YEAR - 70)
        m = self.q('SELECT * FROM measurements')[0]
        age_at = int(m['measured_at'][:4]) - u['birth_year']
        self.assertEqual(json.loads(m['result'])['clinical']['age'], age_at)
        body = json.loads(self.q('SELECT * FROM notifications')[0]['body'])
        self.assertEqual(body['age'], age_at)
        rmssd = next(r for r in body['rows'] if r['key'] == 'RMSSD')
        self.assertTrue(rmssd['age_based'])
        self.assertEqual(rmssd['standard'], '7 – 40')
        self.assertIn(f'{age_at} tuổi', self.c.get('/staff/').get_data(as_text=True))
        self.assertTrue(self.q("SELECT * FROM audit_log WHERE action = 'update_basic'"))
        mp = self.c.get(f'/measurements/{m["id"]}').get_data(as_text=True)
        self.assertIn('so với ngưỡng của nhóm', mp)
        self.assertIn('theo tuổi: nhóm ≥ 65 tuổi', mp)
        # nhập nhanh giới tính + chiều cao → ngưỡng RMSSD theo giới (nữ ≥ 65: 6 – 41), chiều cao lưu vào hồ sơ
        self.post(f'/nguoi-benh/{u["id"]}/thong-tin', dict(age='70', male='0', height_cm='158'))
        u2 = self.q("SELECT * FROM users WHERE code = 'P020-1'")[0]
        self.assertEqual((u2['male'], u2['height_cm']), (0, 158))
        body = json.loads(self.q('SELECT * FROM notifications')[0]['body'])
        rm = next(r for r in body['rows'] if r['key'] == 'RMSSD')
        self.assertEqual((rm['standard'], rm['basis']), ('6 – 41', 'theo tuổi: nhóm ≥ 65 tuổi, nữ'))
        self.assertEqual(json.loads(self.q('SELECT * FROM measurements')[0]['result'])['clinical']['male'], 0)
        # tuổi không hợp lệ → báo lỗi, không đổi
        self.post(f'/nguoi-benh/{u["id"]}/tuoi', dict(age='5'))
        self.assertEqual(self.q("SELECT birth_year FROM users WHERE code = 'P020-1'")[0]['birth_year'], YEAR - 70)
        # xóa tuổi → quay về ngưỡng chung
        self.post(f'/nguoi-benh/{u["id"]}/tuoi', dict(age=''))
        self.assertIsNone(json.loads(self.q('SELECT * FROM notifications')[0]['body'])['age'])

    def test_profile_form_accepts_age(self):
        self.admin()
        self.sync(frame_source(sheet_rows('P021-1', self.good, self.rng)), now=NOW)
        u = self.q("SELECT * FROM users WHERE code = 'P021-1'")[0]
        form = self.c.get(f'/users/{u["id"]}/profile').get_data(as_text=True)
        self.assertIn('id="age"', form)
        r = self.post(f'/users/{u["id"]}/profile', dict(age='45', birth_year=''))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.q("SELECT birth_year FROM users WHERE code = 'P021-1'")[0]['birth_year'], YEAR - 45)
        r = self.post(f'/users/{u["id"]}/profile', dict(age='45', birth_year='1950'))     # lệch → lỗi, giữ nguyên
        self.assertIn('không khớp', r.get_data(as_text=True))
        self.assertEqual(self.q("SELECT birth_year FROM users WHERE code = 'P021-1'")[0]['birth_year'], YEAR - 45)

    def test_reference_page_shows_age_table(self):
        page = self.c.get('/chi-so').get_data(as_text=True)
        for text in ('id="theo-tuoi"', 'Ngưỡng theo 3 nhóm tuổi', 'Thanh niên', 'Trung niên', 'Cao tuổi', '7 – 40',
                     '14 – 75', '15 – 78', 'Voss', 'Wieling', '≥ 18', '≥ 13'):
            self.assertIn(text, page)


if __name__ == '__main__':
    unittest.main()
