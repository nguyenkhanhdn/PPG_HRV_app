from test_sync import SyncBase, frame_source
from ml.phase_quality import technical
import pandas as pd
from pathlib import Path
import json

class SQI070(SyncBase):
    def test_threshold(self):
        q=technical({'SQI':.7},{'phases':{k:{'sqi':v} for k,v in enumerate([.7,.8,.69999])}})
        self.assertTrue(q['whole'])
        self.assertEqual(q['count'],2)
        self.assertFalse(q['complete'])
    def test_isolation(self):
        self.admin()
        self.assertIn('SIM-SQI-17',self.c.get('/admin/thu-sqi').get_data(as_text=True))
        page=self.post('/admin/thu-sqi',dict(session_id='SIM-SQI-17')).get_data(as_text=True)
        self.assertIn('Đạt SQI kỹ thuật',page)
        self.assertIn('3/3 pha',page)
        self.assertIn('TẠO SẴN',page)
        sim=pd.read_csv(Path(__file__).resolve().parents[1]/'data'/'PPG_SIM_24.csv')
        self.sync(frame_source(sim))
        self.assertFalse(self.q("SELECT id FROM users WHERE role='user'"))
        self.assertFalse(self.q("SELECT id FROM measurements"))
        g=sim[sim.session_id=='SIM-SQI-17'].copy()
        g['session_id']='TEST-017'
        self.sync(frame_source(g))
        self.assertFalse(self.q("SELECT * FROM users WHERE role='user'"))
        r=self.q("SELECT * FROM sheet_sessions WHERE session_id='SIM-SQI-17'")[0]
        self.assertTrue(json.loads(r['sqi_report'])['complete'])
        self.assertEqual(r['state'],'simulation')
        self.assertIn('Đạt SQI kỹ thuật', self.c.get('/admin/gsheet').get_data(as_text=True))
        self.assertFalse(self.q("SELECT id FROM notifications"))
