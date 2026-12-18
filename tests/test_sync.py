"""
Kiểm thử các nâng cấp: bảng chỉ số tham chiếu, danh mục người bệnh tự tạo, đồng bộ Google Sheet tự động
(trạng thái phiên, khóa, nguồn gviz), thông báo kết quả trên trang đầu.

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import time
import unittest

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app import gsheet, reference                                   # noqa: E402
from app.db import Database                                         # noqa: E402
from test_app import OLD, YOUNG, Helpers, sheet_rows, sim_signal    # noqa: E402

NOW = time.time()


def frame_source(*frames):
    return gsheet.FrameSource(pd.concat(frames, ignore_index=True))


class SyncBase(Helpers):
    """Tiện ích chung (đăng nhập, tạo người dùng…) + tín hiệu tạo sẵn dùng lại giữa các kiểm thử."""
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(5)
        cls.good, _ = sim_signal(rng, A=0.1)
        cls.bad, _ = sim_signal(rng, A=0.65, age=72)
        cls.rng = rng

    def sync(self, src, now=NOW, owner='test'):
        with self.app.app_context():
            from app.db import get_db
            db = get_db()
            return gsheet.sync(db, self.app.config['TZ'], source=src, now=now, owner=owner)

    def q(self, sql, params=()):
        db = Database(self.app.config['DATABASE_URL'])
        try:
            return db.query(sql, params)
        finally:
            db.close()

    def states(self):
        return {r['session_id']: r['state'] for r in self.q('SELECT session_id, state FROM sheet_sessions')}


# ===================================================================== bảng chỉ số tham chiếu
class ReferenceTest(SyncBase):
    def test_status_rules(self):
        sp = reference.current()
        s = lambda k, v: reference.status_of(v, sp[k])
        self.assertEqual([s('RMSSD', v) for v in (18.9, 19, 42, 75, 75.1)], ['low', 'normal', 'normal', 'normal', 'high'])
        self.assertEqual([s('EI_diff', v) for v in (10, 10.5, 14.9, 15)], ['low', 'border_low', 'border_low', 'normal'])
        self.assertEqual([s('r30_15', v) for v in (1.0, 1.02, 1.04)], ['low', 'border_low', 'normal'])
        self.assertEqual([s('sbp', v) for v in (85, 120, 135, 140)], ['low', 'normal', 'border_high', 'high'])
        self.assertEqual([s('bmi', v) for v in (17, 21, 24, 26)], ['low', 'normal', 'border_high', 'high'])
        self.assertEqual([s('dHR_stand', v) for v in (12, 29.9, 30)], ['normal', 'normal', 'high'])
        self.assertEqual(s('pNN50', 3), 'na')                       # chưa có ngưỡng chuẩn
        self.assertEqual(s('AF_flag', True), 'high')
        self.assertEqual(s('RMSSD', None), 'na')

    def test_evaluate_groups(self):
        ev = reference.evaluate(dict(meanNN=560, RMSSD=12, EI_diff=12, r30_15=1.1, SQI=0.97, AF_flag=False),
                                dict(sbp=150, bmi=21))
        # chỉ 3 kết luận: E–I 12 (giới hạn theo Ewing) → Thấp; HA 150 → Cao
        self.assertEqual({i['key'] for i in ev['low']}, {'RMSSD', 'EI_diff'})
        self.assertEqual({i['key'] for i in ev['high']}, {'HR', 'sbp'})
        self.assertEqual(ev['border'], [])
        self.assertIn('bmi', {i['key'] for i in ev['normal']})
        self.assertEqual({i['status'] for i in ev['rows']}, {'low', 'normal', 'high'})
        self.assertEqual({i['color'] for i in ev['rows'] if i['status'] != 'normal'}, {'orange'})
        self.assertEqual({i['color'] for i in ev['rows'] if i['status'] == 'normal'}, {'green'})
        self.assertEqual(ev['rows'][0]['status'] != 'normal', True)          # chỉ số bất thường lên trước
        self.assertNotIn('SQI', {i['key'] for i in ev['rows']})               # chất lượng tín hiệu không phải chỉ số y khoa
        rmssd = next(i for i in ev['rows'] if i['key'] == 'RMSSD')
        self.assertEqual(reference.short(rmssd), 'RMSSD: 12 / 19 – 75 ms → Thấp')
        sbp = next(i for i in ev['rows'] if i['key'] == 'sbp')
        self.assertEqual(reference.short(sbp), 'Huyết áp tâm thu tự đo: 150 / 90 – 129 mmHg → Cao')
        lf = reference.evaluate(dict(lnLF=float(np.log1p(150))))['rows'][0]     # LF hiển thị ms², chuẩn 193 – 1.009
        self.assertEqual(reference.short(lf), 'LF – công suất tần số thấp: 150 / 193 – 1.009 ms² → Thấp')

    def test_reference_page_is_public_and_admin_can_edit(self):
        r = self.c.get('/chi-so')
        self.assertEqual(r.status_code, 200)
        page = r.get_data(as_text=True)
        for text in ('Bảng chỉ số tham chiếu', 'RMSSD', '19 – 75', 'Theo Ewing: 11–14', '193 – 1.009', 'Nunan', 'giá trị đo / ngưỡng chuẩn'):
            self.assertIn(text, page)
        self.assertNotIn('Chỉnh ngưỡng', page)
        self.assertEqual(self.post('/chi-so/nguong', {'RMSSD.norm_lo': '25'}).status_code, 403)
        self.admin()
        # lấy đúng giá trị đang hiển thị trên biểu mẫu (LF/HF theo ms²), chỉ đổi RMSSD
        page = self.c.get('/chi-so').get_data(as_text=True)
        import re
        form = dict(re.findall(r'name="([A-Za-z0-9_]+\.[a-z_]+)" value="([^"]*)"', page))
        self.assertEqual((form['lnLF.norm_lo'], form['lnLF.norm_hi'], form['lnHF.norm_hi']), ('193', '1009', '3630'))
        form['RMSSD.norm_lo'] = '25'
        self.post('/chi-so/nguong', form)
        db = Database(self.app.config['DATABASE_URL'])
        self.assertEqual(reference.status_of(22, reference.current(db)['RMSSD']), 'low')
        self.assertEqual(set(reference.load_overrides(db)), {'RMSSD'})      # LF/HF không bị đổi do quy đổi đơn vị
        db.close()
        self.assertIn('đã chỉnh', self.c.get('/chi-so').get_data(as_text=True))
        bad = dict(form, **{'RMSSD.norm_lo': '90'})                 # 90 > cận trên 75 → từ chối
        r = self.post('/chi-so/nguong', bad)
        self.assertIn('tăng dần', self.c.get(r.headers['Location']).get_data(as_text=True))
        self.post('/chi-so/nguong', dict(action='reset'))
        db = Database(self.app.config['DATABASE_URL'])
        self.assertEqual(reference.status_of(22, reference.current(db)['RMSSD']), 'normal')
        db.close()


# ===================================================================== danh mục người bệnh + đồng bộ
class SessionModeTest(SyncBase):
    """Mặc định: mỗi session_id là một người bệnh."""

    def test_real_sheet_layout_gives_patients_1_to_4(self):
        self.admin()
        src = frame_source(*[sheet_rows(s, self.good, self.rng) for s in ('P009-3', 'P008-1', 'P009-2', 'P009-1')])
        self.sync(src)
        got = [(r['patient_no'], r['full_name'], r['code']) for r in
               self.q("SELECT * FROM users WHERE role = 'user' ORDER BY patient_no")]
        self.assertEqual(got, [(1, 'Người bệnh 01', 'P008-1'), (2, 'Người bệnh 02', 'P009-1'),
                               (3, 'Người bệnh 03', 'P009-2'), (4, 'Người bệnh 04', 'P009-3')])
        self.assertEqual(len(self.q('SELECT id FROM measurements')), 4)
        # Yêu cầu cũ không được gộp hai mã khác nhau.
        self.post('/admin/gsheet', dict(action='patient_mode', mode='prefix'))
        self.post('/admin/gsheet', dict(action='patient_mode', mode='session'))
        got = [(r['patient_no'], r['code']) for r in self.q("SELECT * FROM users WHERE role = 'user' ORDER BY patient_no")]
        self.assertEqual(got, [(1, 'P008-1'), (2, 'P009-1'), (3, 'P009-2'), (4, 'P009-3')])
        self.assertEqual(len(self.q('SELECT id FROM measurements')), 4)
        self.assertIn('Mã người bệnh', self.c.get('/admin/gsheet').get_data(as_text=True))
        # phiên mới → người bệnh kế tiếp
        self.sync(frame_source(sheet_rows('P010-1', self.good, self.rng)), now=NOW + 15)
        self.assertEqual(self.q("SELECT full_name FROM users WHERE code = 'P010-1'")[0]['full_name'], 'Người bệnh 05')


class SyncTest(SyncBase):
    """Cấu hình cũ prefix phải được thay thế bởi mã đầy đủ."""

    def setUp(self):
        super().setUp()
        db = Database(self.app.config['DATABASE_URL'])
        gsheet.set_setting(db, 'patient_mode', 'prefix')
        db.commit()
        db.close()

    def test_full_flow(self):
        self.admin()
        self.make_user('lan', code='P001-1', **YOUNG)                 # người bệnh số 1
        self.make_user('hung', code='P002-1', **OLD)                  # người bệnh số 2
        junk = self.rng.normal(0, 1, 42000)
        src = frame_source(
            sheet_rows('P001-1', self.good, self.rng, invert=True, dropout=0.003),
            sheet_rows('P001-2', self.good[:3000], self.rng),       # đang đo (30 s pha nghỉ)
            sheet_rows('P002-1', self.bad, self.rng),
            sheet_rows('P002-2', junk, self.rng),                   # không phải sóng mạch → cần đo lại
            sheet_rows('p777-1', self.good, self.rng),              # mã mới, chữ thường → tạo P777
            sheet_rows('BAD ID!', self.good[:100], self.rng))
        rep = self.sync(src)
        self.assertTrue(rep['ok'])
        self.assertEqual(self.states(), {'P001-1': 'imported', 'P001-2': 'waiting', 'P002-1': 'imported',
                                         'P002-2': 'rejected', 'p777-1': 'imported', 'BAD ID!': 'invalid'})
        # phiên tín hiệu kém bị chưa đạt kiểm tra toàn phiên: không lần đo, không thông báo
        self.assertFalse(self.q("SELECT id FROM measurements WHERE session_id = 'P002-2'"))
        # người bệnh mới: mã viết hoa, tên "Người bệnh 05", chưa cấp đăng nhập
        p = self.q("SELECT * FROM users WHERE code = 'P777-1'")[0]
        self.assertEqual((p['full_name'], p['patient_no'], p['origin'], p['can_login'], p['role']),
                         ('Người bệnh 05', 5, 'gsheet', 0, 'user'))
        # mỗi phiên nhập một lần tạo một thông báo với các chỉ số thấp/cao
        notes = {n['session_id']: n for n in self.q('SELECT * FROM notifications')}
        self.assertEqual(set(notes), {'P001-1', 'P002-1', 'p777-1'})
        b2 = json.loads(notes['P002-1']['body'])
        self.assertEqual((notes['P002-1']['level'], notes['P002-1']['severity']), ('CẦN KHÁM', 2))
        st2 = {r['key']: r for r in b2['rows']}
        self.assertTrue({'RMSSD', 'EI_diff'} & {k for k, r in st2.items() if r['status'] == 'low'})
        self.assertEqual(set(st2['RMSSD']) >= {'value', 'standard', 'status_label', 'unit'}, True)
        # người bệnh nam 70 tuổi: RMSSD so với ngưỡng nhóm ≥ 65 tuổi, nam (Voss 2015), không phải ngưỡng chung 19 – 75
        self.assertEqual((st2['RMSSD']['standard'], st2['RMSSD']['unit'], st2['RMSSD']['basis']),
                         ('7 – 39', 'ms', 'theo tuổi: nhóm ≥ 65 tuổi, nam'))
        self.assertGreaterEqual(b2['age'], 65)
        self.assertEqual(sum(b2['counts'].values()), len(b2['rows']))
        b7 = json.loads(notes['p777-1']['body'])
        self.assertTrue(b7['new_patient'])
        self.assertIn('tuổi', b7['missing_profile'])
        self.assertIsNone(b7['age'])                                # người bệnh tự tạo: chưa có tuổi → ngưỡng chung
        self.assertEqual({r['key']: r['standard'] for r in b7['rows']}.get('RMSSD', '19 – 75'), '19 – 75')
        # đồng bộ lại: không nhập trùng, không thêm thông báo
        self.sync(src, now=NOW + 15)
        self.assertEqual(len(self.q('SELECT id FROM measurements')), 3)
        self.assertEqual(len(self.q('SELECT id FROM notifications')), 3)
        self.assertEqual(self.states()['P002-2'], 'rejected')       # không phân tích lại khi dữ liệu không đổi

        # trang đầu của nhân viên y tế hiển thị thông báo + chỉ số thấp
        home = self.c.get('/staff/').get_data(as_text=True)
        self.assertIn('Thông báo chưa xem', home)
        self.assertIn('Người bệnh 05', home)
        self.assertIn('Giá trị đo / Ngưỡng chuẩn', home)
        self.assertRegex(home, r'<span class="concl low"[^>]*>Thấp</span>')
        self.assertRegex(home, r'<span class="concl normal"[^>]*>Bình thường</span>')
        # thăm dò: chỉ trả thông báo mới hơn mốc
        last = max(n['id'] for n in notes.values())
        self.assertEqual(self.c.get(f'/thong-bao/poll?after={last}').json['items'], 0)
        self.assertEqual(self.c.get(f'/thong-bao/poll?after={last - 1}').json['items'], 1)
        poll = self.c.get('/thong-bao/poll?after=0').json
        self.assertEqual((poll['items'], poll['unacked']), (3, 3))
        self.assertTrue(poll['sync']['ok'])
        # đánh dấu đã xem
        self.post(f'/thong-bao/{last}/da-xem')
        self.assertEqual(self.c.get('/thong-bao/poll?after=0').json['unacked'], 2)
        self.post('/thong-bao/da-xem-tat-ca')
        self.assertEqual(self.c.get('/thong-bao/poll?after=0').json['unacked'], 0)

        # phiên đang đo ghi tiếp cho đủ 3 pha → được nhập ở lượt sau
        src2 = frame_source(
            sheet_rows('P001-1', self.good, self.rng), sheet_rows('P001-2', self.good, self.rng),
            sheet_rows('P002-1', self.bad, self.rng), sheet_rows('P002-2', junk, self.rng),
            sheet_rows('p777-1', self.good, self.rng))
        self.sync(src2, now=NOW + 30)
        self.assertEqual(self.states()['P001-2'], 'imported')

        # xóa lần đo → phiên bị bỏ qua, không nhập lại khi đồng bộ
        mid = self.q("SELECT id FROM measurements WHERE session_id = 'P001-1'")[0]['id']
        self.post(f'/measurements/{mid}/delete')
        self.sync(src2, now=NOW + 45)
        self.assertEqual(self.states()['P001-1'], 'ignored')
        self.assertFalse(self.q("SELECT id FROM measurements WHERE session_id = 'P001-1'"))
        # "Phân tích lại" → nhập lại
        self.post('/admin/gsheet', dict(action='reprocess', session_id='P001-1'))
        self.sync(src2, now=time.time())
        self.assertEqual(self.states()['P001-1'], 'imported')

        # danh mục người bệnh
        page = self.c.get('/nguoi-benh/').get_data(as_text=True)
        for text in ('Danh mục người bệnh', 'P777-1', 'Người bệnh 05', 'Đã phân tích', 'Chi tiết kết quả đo', 'Cần bổ sung hồ sơ'):
            self.assertIn(text, page)
        self.assertNotIn('<th>Nguồn tạo</th>',page)
        self.assertNotIn('<th>Đăng nhập</th>',page)
        self.assertIn('P777-1', self.c.get('/nguoi-benh/?loc=thieu').get_data(as_text=True))
        self.assertNotIn('P777-1', self.c.get('/nguoi-benh/?loc=thieu&q=p001').get_data(as_text=True))

        # trang người bệnh: bảng đánh giá chỉ số; trang Google Sheet hiển thị trạng thái phiên
        uid = p['id']
        self.assertIn('Đánh giá các chỉ số', self.c.get(f'/users/{uid}').get_data(as_text=True))
        gs = self.c.get('/admin/gsheet').get_data(as_text=True)
        for text in ('Các phiên trên sheet', 'Lịch sử ngoài tab', 'Phân tích lại', 'Đồng bộ tự động', 'chưa đạt kiểm tra toàn phiên'):
            self.assertIn(text, gs)
        self.assertIn('Mã không hợp lệ', self.c.get('/admin/gsheet?state=history').get_data(as_text=True))
        self.assertIn('P002-2', gs[gs.index('Các phiên trên sheet'):])
        self.assertIn('P002-2', self.c.get('/admin/gsheet?state=rejected').get_data(as_text=True))

    def test_newest_results_on_top(self):
        self.admin()
        t = NOW
        for i, code in enumerate(('F01', 'F02', 'F03')):           # ba người đo lần lượt, cách nhau 1 phút
            self.sync(frame_source(*[sheet_rows(f'{c}-1', self.good, self.rng) for c in ('F01', 'F02', 'F03')[:i + 1]]),
                      now=t + 60 * i)
            db = Database(self.app.config['DATABASE_URL'])
            ts = gsheet._iso(t + 60 * i)
            db.execute('UPDATE notifications SET created_at = ? WHERE session_id = ?', [ts, f'{code}-1'])
            db.execute('UPDATE measurements SET measured_at = ? WHERE session_id = ?', [ts, f'{code}-1'])
            db.close()
        pos = lambda page, *codes: [page.index(c) for c in codes]
        home = self.c.get('/staff/').get_data(as_text=True)
        feed = home[home.index('data-feed'):home.index('Danh sách theo dõi')]
        p = pos(feed, 'F03-1', 'F02-1', 'F01-1')
        self.assertEqual(p, sorted(p))                              # thông báo: mới nhất trên cùng
        lst = home[home.index('Danh sách theo dõi'):]
        p = pos(lst, '>F03-1<', '>F02-1<', '>F01-1<')
        self.assertEqual(p, sorted(p))                              # danh sách theo dõi: mới nhất trên cùng
        reg = self.c.get('/nguoi-benh/').get_data(as_text=True)
        p = pos(reg, '>Người bệnh 03<', '>Người bệnh 02<', '>Người bệnh 01<')
        self.assertEqual(p, sorted(p))                              # danh mục: người bệnh mới nhất trên cùng
        p = pos(self.c.get('/thong-bao/').get_data(as_text=True), 'F03-1', 'F02-1', 'F01-1')
        self.assertEqual(p, sorted(p))

    def test_four_sessions_give_patients_1_to_4(self):
        """Sheet có 4 mã người bệnh / 4 phiên → Người bệnh 01, 2, 3, 4 theo thứ tự session_id, kể cả khi đã nạp dữ liệu
        mẫu; phiên đang đo dở đã tạo hồ sơ."""
        self.admin()
        db = Database(self.app.config['DATABASE_URL'])
        from app.services import ensure_patient
        for c in ('SIM-001', 'SIM-002'):                                   # dữ liệu mẫu không chiếm số
            ensure_patient(db, c, origin='seed', is_synthetic=1, full_name=f'Người mẫu {c}')
        db.close()
        src = frame_source(sheet_rows('P004-1', self.good, self.rng), sheet_rows('P002-3', self.good, self.rng),
                           sheet_rows('P010-1', self.good[:5000], self.rng),     # đang đo
                           sheet_rows('P001-5', self.good, self.rng))
        rep = self.sync(src)
        got = {r['code']: (r['patient_no'], r['full_name']) for r in self.q("SELECT * FROM users WHERE role = 'user'")}
        self.assertEqual(got, {'P001-5': (1, 'Người bệnh 01'), 'P002-3': (2, 'Người bệnh 02'), 'P004-1': (3, 'Người bệnh 03'),
                               'P010-1': (4, 'Người bệnh 04'), 'SIM-001': (None, 'Người mẫu SIM-001'), 'SIM-002': (None, 'Người mẫu SIM-002')})
        self.assertEqual([p['code'] for p in rep['new_patients']], ['P001-5', 'P002-3', 'P004-1', 'P010-1'])
        self.assertEqual(self.states()['P010-1'], 'waiting')
        # danh mục mặc định chỉ hiện người bệnh thật, mới nhất trên cùng; dữ liệu mẫu ở mục riêng
        page = self.c.get('/nguoi-benh/').get_data(as_text=True)
        self.assertNotIn('SIM-001', page)
        pos = [page.index(f'>Người bệnh {i:02d}<') for i in (1, 4, 2, 3)]
        self.assertEqual(pos, sorted(pos))
        self.assertIn('SIM-001', self.c.get('/nguoi-benh/?loc=mau').get_data(as_text=True))
        # phiên mới của người bệnh cũ không tạo người bệnh mới; mã mới nhận số kế tiếp
        self.sync(frame_source(sheet_rows('P001-6', self.good, self.rng), sheet_rows('P007-1', self.good, self.rng)),
                  now=NOW + 15)
        got = {r['code']: r['patient_no'] for r in self.q("SELECT * FROM users WHERE patient_no IS NOT NULL")}
        self.assertEqual(got, {'P001-5': 1, 'P002-3': 2, 'P004-1': 3, 'P010-1': 4, 'P001-6': 5, 'P007-1': 6})

    def test_renumber_old_database(self):
        """CSDL của phiên bản trước: dữ liệu mẫu chiếm số 1–63, người bệnh từ sheet là 64, 65 → đánh số lại 1, 2."""
        self.admin()
        self.sync(frame_source(sheet_rows('P002-1', self.good, self.rng), sheet_rows('P001-1', self.good, self.rng)))
        db = Database(self.app.config['DATABASE_URL'])
        from app.services import ensure_patient, renumber_patients
        ensure_patient(db, 'SIM-001', origin='seed', is_synthetic=1)
        db.execute("UPDATE users SET patient_no = NULL WHERE role = 'user'")
        db.execute("UPDATE users SET patient_no = 1, full_name = 'Người bệnh 01' WHERE code = 'SIM-001'")
        db.execute("UPDATE users SET patient_no = 64, full_name = 'Người bệnh 64' WHERE code = 'P001-1'")
        db.execute("UPDATE users SET patient_no = 65, full_name = 'Bà Lan' WHERE code = 'P002-1'")   # tên đã sửa tay
        db.commit()
        db.close()
        r = self.post('/nguoi-benh/danh-so-lai')
        self.assertIn('Đã đánh số lại 2 người bệnh', self.c.get(r.headers['Location']).get_data(as_text=True))
        got = {r['code']: (r['patient_no'], r['full_name']) for r in self.q("SELECT * FROM users WHERE role = 'user'")}
        self.assertEqual(got, {'P001-1': (1, 'Người bệnh 01'), 'P002-1': (2, 'Bà Lan'), 'SIM-001': (None, 'Người mẫu SIM-001')})
        # người bệnh mới sau khi đánh số lại nhận số 3
        self.sync(frame_source(sheet_rows('P003-1', self.good, self.rng)), now=NOW + 15)
        self.assertEqual(self.q("SELECT patient_no FROM users WHERE code = 'P003-1'")[0]['patient_no'], 3)

    def test_patient_numbers_are_never_reused(self):
        self.admin()
        src = frame_source(sheet_rows('A01-1', self.good, self.rng), sheet_rows('A02-1', self.good, self.rng))
        self.sync(src)
        nos = {r['code']: r['patient_no'] for r in self.q("SELECT code, patient_no FROM users WHERE role = 'user'")}
        self.assertEqual(nos, {'A01-1': 1, 'A02-1': 2})
        uid = self.q("SELECT id FROM users WHERE code = 'A02-1'")[0]['id']
        self.post(f'/admin/users/{uid}', dict(action='delete'))
        self.assertEqual(self.states()['A02-1'], 'ignored')          # dữ liệu của người đã xóa không quay lại
        self.sync(frame_source(sheet_rows('A02-1', self.good, self.rng), sheet_rows('A03-1', self.good, self.rng)),
                  now=NOW + 15)
        rows = {r['code']: (r['patient_no'], r['full_name']) for r in self.q("SELECT * FROM users WHERE role = 'user'")}
        self.assertEqual(rows, {'A01-1': (1, 'Người bệnh 01'), 'A03-1': (3, 'Người bệnh 03')})
        # người bệnh do quản trị viên tạo cũng nhận số kế tiếp và tên mặc định
        self.make_user('moi')
        self.assertEqual(self.q("SELECT patient_no, full_name FROM users WHERE username = 'moi'")[0],
                         dict(patient_no=4, full_name='Người bệnh 04'))

    def test_code_belonging_to_staff_is_not_hijacked(self):
        self.admin()
        self.make_user('yte', role='staff', code='YT01-1')
        self.sync(frame_source(sheet_rows('YT01-1', self.good, self.rng)))
        self.assertEqual(self.states()['YT01-1'], 'error')
        self.assertFalse(self.q('SELECT id FROM measurements'))

    def test_session_completion_rules(self):
        """Đủ 60 s pha đứng → nhập ngay. Pha đứng 45 s → chờ dữ liệu đứng yên 45 s. Bỏ dở → sau 10 phút."""
        self.admin()
        short = sheet_rows('B01-1', self.good[:40500], self.rng)    # đứng 45 s
        stalled = sheet_rows('B02-1', self.good[:20000], self.rng)  # dừng ở pha nghỉ 200 s
        src = frame_source(short, stalled)
        self.sync(src, now=NOW)
        self.assertEqual(self.states(), {'B01-1': 'waiting', 'B02-1': 'waiting'})
        detail = self.q("SELECT detail FROM sheet_sessions WHERE session_id = 'B02-1'")[0]['detail']
        self.assertIn('Pha nghỉ: 200/300 s', detail)
        self.sync(src, now=NOW + 30)
        self.assertEqual(self.states()['B01-1'], 'waiting')
        self.sync(src, now=NOW + 50)
        self.assertEqual(self.states()['B01-1'], 'imported')
        m = self.q("SELECT result FROM measurements WHERE session_id = 'B01-1'")[0]
        self.assertTrue(any('Pha đứng chỉ dài 45 s' in w for w in json.loads(m['result'])['warnings']))
        self.sync(src, now=NOW + 700)
        self.assertEqual(self.states()['B02-1'], 'abandoned')
        # thiết bị ghi tiếp → phiên bỏ dở quay lại hàng chờ và được nhập
        self.sync(frame_source(short, sheet_rows('B02-1', self.good, self.rng)), now=NOW + 715)
        self.assertEqual(self.states()['B02-1'], 'imported')

    def test_max_imports_per_run(self):
        self.admin()
        frames = [sheet_rows(f'C{i:02d}-1', self.good, self.rng) for i in range(3)]
        with self.app.app_context():
            from app.db import get_db
            rep = gsheet.sync(get_db(), self.app.config['TZ'], source=frame_source(*frames), now=NOW, max_imports=2)
        self.assertEqual(len(rep['imported']), 2)
        self.assertIn('Còn 1 phiên', rep['note'])
        self.sync(frame_source(*frames), now=NOW + 15)
        self.assertEqual(set(self.states().values()), {'imported'})

    def test_lease_prevents_parallel_runs(self):
        db = Database(self.app.config['DATABASE_URL'])
        self.assertTrue(gsheet.acquire_lease(db, 'A', now=NOW))
        self.assertFalse(gsheet.acquire_lease(db, 'B', now=NOW + 1))
        self.assertTrue(gsheet.acquire_lease(db, 'A', now=NOW + 2))      # chủ cũ gia hạn được
        self.assertTrue(gsheet.acquire_lease(db, 'B', now=NOW + gsheet.LEASE_SECONDS + 5))   # hết hạn → người khác lấy
        gsheet.release_lease(db, 'B')
        self.assertTrue(gsheet.acquire_lease(db, 'A', now=NOW + gsheet.LEASE_SECONDS + 6))
        db.close()
        # trong lúc khóa bị giữ, lượt đồng bộ khác trả về "bận" và không làm gì
        db = Database(self.app.config['DATABASE_URL'])
        gsheet.acquire_lease(db, 'other', now=time.time())
        db.close()
        rep = self.sync(frame_source(sheet_rows('D01-1', self.good, self.rng)), now=time.time())
        self.assertTrue(rep['busy'])
        self.assertEqual(self.states(), {})

    def test_sheet_error_reported_on_home(self):
        self.admin()

        def boom(url):
            raise gsheet.SheetError('Sheet chưa được chia sẻ công khai')
        gsheet.open_source = boom
        self.post('/admin/gsheet', dict(action='sync'))
        home = self.c.get('/staff/').get_data(as_text=True)
        self.assertIn('Đồng bộ lỗi', home)
        self.assertIn('chưa được chia sẻ công khai', home)
        self.assertFalse(self.c.get('/thong-bao/poll?after=0').json['sync']['ok'])

    def test_auto_patient_login_needs_password_from_admin(self):
        self.admin()
        self.sync(frame_source(sheet_rows('E01-1', self.good, self.rng)))
        u = self.q("SELECT * FROM users WHERE code = 'E01-1'")[0]
        c = self.app.test_client()
        self.assertEqual(self.login(u['username'], 'whatever123', c).status_code, 200)   # không đăng nhập được
        self.post(f'/admin/users/{u["id"]}', dict(action='reset_password', new_password='Temp#12345'))
        c = self.client_for(u['username'])
        page = c.get(f'/users/{u["id"]}').get_data(as_text=True)
        self.assertIn('Đánh giá các chỉ số', page)
        self.assertIn('data-watch', page)                          # trang người bệnh tự kiểm tra kết quả mới
        poll = c.get('/thong-bao/poll?after=0').json
        self.assertEqual(poll['items'], 1)                          # chỉ thấy thông báo của mình
        self.assertEqual(c.post(f'/thong-bao/1/da-xem', data={'csrf_token': self.csrf(c)}).status_code, 403)
        self.assertEqual(c.get('/nguoi-benh/').status_code, 403)


# ===================================================================== đọc Google Sheet qua gviz
class GvizTest(unittest.TestCase):
    URL = gsheet.DEFAULT_URL

    def fake_get(self, data):
        calls = []

        def get(url, timeout=60):
            calls.append(url)
            q = gsheet.urllib.parse.unquote(url.split('tq=', 1)[1]) if 'tq=' in url else ''
            if q == 'select * limit 1':
                return b'"session_id","t_ms","phase","amplitude_AU"\n"P001-5","0","rest","0"\n'
            if 'group by' in q:
                g = gsheet.summarize(data)
                out = '"session_id","phase","count t_ms","min t_ms","max t_ms"\n'
                for _, r in g.iterrows():                           # số theo định dạng vi-VN có dấu chấm nghìn
                    out += f'"{r.session_id}","{r.phase}","{int(r.n):,}","{int(r.t_min):,}","{int(r.t_max):,}"\n'.replace(',', '.')
                return out.replace('"."', '","').encode()
            if 'where A =' in q:
                sid = q.split("'")[1]
                return data[data.session_id == sid][['session_id', 't_ms', 'phase', 'amplitude_AU']].to_csv(index=False).encode()
            raise AssertionError(q)
        return get, calls

    def test_summary_and_session_queries(self):
        rng = np.random.default_rng(1)
        x, _ = sim_signal(rng)
        data = pd.concat([sheet_rows('P001-5', x, rng), sheet_rows('P002-1', x[:5000], rng)])
        get, calls = self.fake_get(data)
        src = gsheet.GvizSource(self.URL, get=get)
        s = src.summary()
        p1 = gsheet.phase_info(s[s.session_id == 'P001-5'])
        self.assertEqual((p1['n'], p1['fs'], p1['rest'], p1['deep'], round(p1['stand'], 2)), (4200, 10.0, 300.0, 60.0, 60.0))
        self.assertTrue(gsheet.readiness(p1, 0)[0])
        p2 = gsheet.phase_info(s[s.session_id == 'P002-1'])
        self.assertEqual((p2['present'], gsheet.readiness(p2, 999)[0]), (['rest'], False))
        df = src.session('P001-5')
        self.assertEqual(len(df), 4200)
        self.assertTrue(all('docs.google.com/spreadsheets/d/' in c and '/gviz/tq?' in c for c in calls))
        self.assertIn('group%20by', calls[1])

    def test_fallback_to_full_export(self):
        rng = np.random.default_rng(2)
        x, _ = sim_signal(rng)
        csv = sheet_rows('P001-5', x, rng).to_csv(index=False).encode()
        saved = gsheet.http_get

        def get(url, timeout=60):
            if '/gviz/' in url:
                raise gsheet.SheetError('gviz tạm lỗi')
            self.assertIn('/export?format=csv&gid=1684950532', url)
            return csv
        gsheet.http_get = get
        try:
            src, summ, note = gsheet.open_source(self.URL)
        finally:
            gsheet.http_get = saved
        self.assertEqual(src.kind, 'export')
        self.assertIn('tải cả tab', note)
        self.assertEqual(int(summ.n.sum()), 4200)

    def test_number_parsing(self):
        t = gsheet.to_number(pd.Series(['419.990', '1.234.567', '419,990', '12', None]), integer=True)
        self.assertEqual(t.tolist()[:4], [419990, 1234567, 419990, 12])
        self.assertTrue(np.isnan(t[4]))
        a = gsheet.to_number(pd.Series(['0,5', '-3,25', '0.001134', '883']))
        self.assertEqual(a.tolist(), [0.5, -3.25, 0.001134, 883])


if __name__ == '__main__':
    unittest.main()
