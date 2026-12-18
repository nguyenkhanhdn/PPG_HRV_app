from test_sync import SyncBase
from app.sheet_display import annotate
from app.db import Database
from app import gsheet
import json

class Display(SyncBase):
    def test_ratings(self):
        self.admin()
        db=Database(self.app.config['DATABASE_URL'])
        rows=[dict(session_id='SIM-SQI-01',demo_source='{"source":"P008-1"}',on_sheet=1,data_changed=0,state='simulation',sqi_report=json.dumps(dict(complete=True,rest_hr=x))) for x in (59,60,100,101,None,78)]
        rows[-1]['data_changed']=1
        annotate(db,rows)
        self.assertEqual([s['rating'] for s in rows],['Thấp','Bình thường','Bình thường','Cao',None,None])
        self.assertEqual(rows[0]['sample']['height_cm'],'167 *')
        gsheet._upsert(db,'SIM-SQI-01',first_seen_at=gsheet._iso(100),last_change_at=gsheet._iso(100),state='simulation',demo_source='{"source":"P008-1"}',sqi_report=json.dumps(dict(complete=True,rest_hr=59,count=3,sqi=.89)))
        gsheet.set_setting(db,'profile_snapshot',json.dumps({'P008-1':{}}))
        db.commit()
        db.close()
        page=self.c.get('/admin/gsheet').get_data(as_text=True)
        self.assertIn('<strong>P008-1</strong>',page)
        self.assertIn('<td class="pulse-status"><span class="badge amber">Thấp</span></td>',page)
        self.assertIn('Đề xuất',page)
        self.assertIn('Hồ sơ theo mã Sheet (1)',self.c.get('/nguoi-benh/').get_data(as_text=True))
