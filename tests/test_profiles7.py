import io
from test_sync import SyncBase, frame_source, sheet_rows
from app.services import profile_gaps

class Profiles7(SyncBase):
    def setUp(self):
        super().setUp()
        self.admin()
        self.sync(frame_source(sheet_rows('P014-3',self.good[:2000],self.rng)))
    def real(self):
        return self.q("SELECT * FROM users WHERE code='P014-3'")[0]
    def test_demo_separate(self):
        for _ in range(2):
            self.post('/nguoi-benh/tao-mau')
        demo=self.q("SELECT * FROM users WHERE is_synthetic=1")
        self.assertEqual(len(demo),24)
        self.assertTrue(all(not profile_gaps(u) and not u['can_login'] for u in demo))
        self.assertEqual(len(profile_gaps(self.real())),7)
        self.assertIn('Đủ 7/7',self.c.get('/nguoi-benh/?loc=mau').get_data(as_text=True))
    def test_manual(self):
        uid=self.real()['id']
        self.post(f'/nguoi-benh/{uid}/thong-tin',dict(age='47',male='0',height_cm='162.5',weight_kg='54,5',sbp='110',dm='0',htn='0'))
        self.assertFalse(profile_gaps(self.real()))
        self.assertEqual(self.real()['weight_kg'],54.5)
        self.assertIn('BMI 20,6',self.c.get('/nguoi-benh/').get_data(as_text=True))
    def test_csv(self):
        base=self.c.get('/nguoi-benh/mau-ho-so.csv').data
        self.assertIn(b'P014-3',base)
        payload=base.replace(b',,,,,,,',b',35,1,169,62,120,0,0')
        def send(b):
            self.post('/nguoi-benh/bo-sung-csv',dict(verified='1',profiles=(io.BytesIO(b),'verified.csv')))
        send(payload+b'UNKNOWN,35,1,169,62,120,0,0\r\n')
        self.assertEqual(len(profile_gaps(self.real())),7)
        send(payload)
        self.assertFalse(profile_gaps(self.real()))
        send(payload.replace(b',62,',b',75,'))
        self.assertEqual(self.real()['weight_kg'],62)
    def test_refresh_same_length(self):
        import numpy as np
        src=frame_source(sheet_rows('P014-3',np.random.default_rng(51).normal(size=len(self.good)),self.rng))
        self.sync(src)
        self.assertEqual(self.states()['P014-3'],'rejected')
        page=self.c.get('/nguoi-benh/').get_data(as_text=True)
        self.assertIn('Chi tiết kết quả đo',page)
        self.assertNotIn('SQI',page)
        self.assertIn('Cần đo lại',page)
        self.assertIn('SQI',self.c.get('/nguoi-benh/ket-qua/P014-3').get_data(as_text=True))
        fixed=frame_source(sheet_rows('P014-3',self.good,self.rng))
        self.sync(fixed)
        self.assertEqual(self.states()['P014-3'],'imported')
        self.post('/nguoi-benh/kiem-tra-lai')
        self.sync(fixed)
        self.assertEqual(self.states()['P014-3'],'imported')
        self.post('/nguoi-benh/kiem-tra-lai')
        self.assertEqual(self.states()['P014-3'],'imported')
        self.assertEqual(len(self.q('SELECT * FROM measurements')),1)
