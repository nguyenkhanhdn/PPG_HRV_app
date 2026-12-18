from test_sync import SyncBase
from app.patient_summary import state,attach,present
import json

class PatientSummary(SyncBase):
    def test_threshold(self):
        v={'state':'rejected'}
        for val,expect in [(.69999,'Cần đo lại'),(.70,'Đã phân tích chỉ số'),(.81,'Đã phân tích chỉ số')]:
            self.assertEqual(state(v,{'sqi':val},{}),expect)
        self.assertEqual(state(v,{'sqi':.88,'phases':{'rest':{'sqi':.63}}},{}),'Cần đo lại')
        self.assertEqual(state({'state':'imported'},{'sqi':.91},{'status':'ok'}),'Đã phân tích')
    def test_ratings(self):
        db=self.db()
        for hr,expected in [(59,'low'),(60,'normal'),(100,'normal'),(101,'high')]:
            v=dict(state='rejected',sqi_report=json.dumps(dict(sqi=.8,complete=True,rest_hr=hr)))
            r=dict(latest=v)
            present(db,[r])
            self.assertEqual(r['metrics'][0]['status'],expected)
            self.assertTrue(r['action'])
        db.close()
    def test_manual(self):
        from test_app import GOOD
        self.admin()
        uid=self.make_user('maria')
        self.post(f'/users/{uid}/measurements/new',dict(mode='manual',**{k:str(v) for k,v in GOOD.items()}))
        page=self.c.get('/nguoi-benh/').get_data(as_text=True)
        for phrase in ('Đã phân tích','Cần bổ sung hồ sơ','Chi tiết kết quả đo','RMSSD'):
            self.assertIn(phrase,page)
        self.assertNotIn('SQI',page)
    def test_technical_only_history(self):
        from test_sync import frame_source,sheet_rows
        from app import gsheet
        from unittest.mock import patch
        self.admin()
        data=frame_source(sheet_rows('P014-1',self.good,self.rng))
        original=gsheet.ppg_session.analyze
        def fixed(*args,**kwargs):
            f,info=original(*args,**kwargs)
            f['SQI']=.81
            info['technical'].update(sqi=.81,complete=True)
            for p in info['phases'].values(): p['sqi']=.85
            return f,info
        with patch.object(gsheet.ppg_session,'analyze',side_effect=fixed):
            self.sync(data)
        self.assertFalse(self.q('SELECT * FROM measurements'))
        page=self.c.get('/nguoi-benh/').get_data(as_text=True)
        self.assertIn('Đã phân tích chỉ số',page)
        self.assertIn('RMSSD',page)
        self.assertNotIn('Chờ đánh giá',page)
        self.sync(frame_source(sheet_rows('OTHER',self.good,self.rng)))
        page=self.c.get('/nguoi-benh/lich-su-chi-so/P014-1').get_data(as_text=True)
        self.assertIn('Đã phân tích chỉ số',page)
        page=self.c.get('/nguoi-benh/ket-qua/P014-1').get_data(as_text=True)
        self.assertIn('SDNN',page)
