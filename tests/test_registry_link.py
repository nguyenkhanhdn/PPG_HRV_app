from test_sync import SyncBase,frame_source,sheet_rows
from app.db import Database
from app.registry import by_code
from app import gsheet
from pathlib import Path
import pandas as pd

class RegistryLinks(SyncBase):
    def test_order_and_paging(self):
        self.admin()
        raw=pd.read_csv(Path('data/PPG_SIM_24.csv'),nrows=8400)
        raw.session_id='P010-1'
        tiny=[sheet_rows('P%03d-1'%i,self.good,self.rng).iloc[:15] for i in range(21,32)]
        self.sync(frame_source(raw,*tiny))
        db=Database(self.app.config['DATABASE_URL'])
        rows=by_code(db)
        self.assertEqual(len(rows['P010-1']),2)
        self.assertEqual(rows['P010-1'][0]['line'],4202)
        db.close()
        for url in ['/nguoi-benh/','/admin/gsheet']:
            html=self.c.get(url+'?size=10').get_data(as_text=True)
            self.assertIn('Trang 1/2',html)
            self.assertIn('P031-1',html.split('name="sort"')[-1].split('<tbody>')[-1].split('</tr>')[0])
            html=self.c.get(url+'?size=10&page=2').get_data(as_text=True)
            self.assertIn('P010-1',html)
    def test_restore_link(self):
        self.admin()
        src=frame_source(sheet_rows('P008-1',self.good,self.rng))
        self.sync(src)
        db=Database(self.app.config['DATABASE_URL'])
        uid=db.scalar("SELECT id FROM users WHERE code='P008-1'")
        db.update('users',uid,{'code':'OLD001'})
        db.close()
        self.sync(src)
        self.assertEqual(self.q("SELECT id FROM users WHERE code='P008-1'")[0]['id'],uid)
        self.assertEqual(len(self.q("SELECT * FROM audit_log WHERE action='restore_code'")),1)
