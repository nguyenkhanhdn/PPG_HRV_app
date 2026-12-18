from test_sync import SyncBase,frame_source,sheet_rows
from app.sheet_profiles import card,extract
import pandas as pd

class SheetProfiles(SyncBase):
    def test_merge(self):
        self.admin()
        d=sheet_rows('P008-1',self.good,self.rng).iloc[:30].copy()
        d['Chiều cao (cm)']=173
        d['Cân nặng']='62,5'
        d['male']=0
        d['dm']=0
        self.sync(frame_source(d))
        def get():
            return self.q("select * from users where code='P008-1'")[0]
        u=get()
        self.assertEqual((u['height_cm'],u['weight_kg'],u['male'],u['dm'],u['sbp']),(173,62.5,0,0,None))
        d['Chiều cao (cm)']=174
        self.sync(frame_source(d))
        self.assertEqual(get()['height_cm'],174)
        d.iloc[1,d.columns.get_loc('Chiều cao (cm)')]=175
        self.sync(frame_source(d))
        self.assertEqual(get()['height_cm'],174)
        self.assertIn('Cần kiểm tra',self.c.get('/admin/gsheet').get_data(as_text=True))
        self.assertIn('Thông tin đối chiếu',self.c.get('/users/'+str(u['id'])).get_data(as_text=True))
        self.assertIsNone(get()['htn'])
    def test_unknown(self):
        p=card('X009',{'male':0,'htn':None})
        self.assertEqual(p['sex'],'Nữ')
        self.assertEqual(p['hypertension'],'—')
        self.assertIn('*',p['height_cm'])
