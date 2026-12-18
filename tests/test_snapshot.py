from test_sync import SyncBase, frame_source, sheet_rows
from app import gsheet
from app.db import Database
from pathlib import Path
import pandas as pd
from unittest.mock import patch
import json

class Snapshot(SyncBase):
    def test_old_invalid_and_doubled(self):
        self.admin()
        db=Database(self.app.config['DATABASE_URL'])
        for sid,state in [('SIM-SQI-01','invalid'),('P010-1','rejected')]:
            gsheet._upsert(db,sid,state=state,detail='old',first_seen_at=gsheet._iso(1),last_change_at=gsheet._iso(1))
        db.close()
        d=pd.read_csv(Path(__file__).resolve().parents[1]/'data'/'PPG_SIM_24.csv',nrows=8400)
        d['session_id']='P010-1'
        src=frame_source(d)
        for _ in range(2):
            result=self.sync(src)
            self.assertEqual(result['counts'],{'simulation':2})
        self.assertEqual(self.q("SELECT on_sheet FROM sheet_sessions WHERE session_id='P010-1'")[0]['on_sheet'],0)
        self.assertFalse(self.q("SELECT * FROM users WHERE role='user'"))
        history=self.c.get('/nguoi-benh/lich-su-chi-so/P010-1').get_data(as_text=True)
        self.assertIn('Tham chiếu kiểm thử · 2 lượt',history)
        page=self.c.get('/admin/gsheet').get_data(as_text=True)
        for name in ['P010-1','SIM-SQI-02','300 / 60 / 60','Lịch sử ngoài tab (1)','Đạt SQI kỹ thuật']:
            self.assertIn(name,page)
        self.assertNotIn('Mã không hợp lệ',page)
        with patch.object(gsheet,'open_source',return_value=(src,src.summary(),None)):
            page=self.post('/admin/gsheet',dict(action='review_phases',session_id='SIM-SQI-02')).get_data(as_text=True)
            self.assertIn('3/3 pha',page)
            self.assertIn('đọc trực tiếp',page)
    def test_unknown_duplicates(self):
        self.admin()
        a=sheet_rows('T1',self.good,self.rng)
        b=sheet_rows('T1',self.bad,self.rng)
        self.sync(frame_source(a,b))
        self.sync(frame_source(a,b))
        self.assertEqual(len(self.q("SELECT id FROM users WHERE role='user'")),1)
        self.assertEqual(len(self.q("SELECT * FROM sheet_sessions WHERE code='T1'")),2)
        page=self.c.get('/nguoi-benh/lich-su-chi-so/T1').get_data(as_text=True)
        self.assertIn('2 lượt',page)
        self.assertIn('RMSSD',page)

    def test_partial_duplicates(self):
        a=sheet_rows('T1',self.good,self.rng)
        self.sync(frame_source(a,a.iloc[:300]))
        self.assertEqual(self.states()['T1'],'error')
        self.assertFalse(self.q('SELECT id FROM measurements'))
