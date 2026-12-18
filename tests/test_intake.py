from test_sync import SyncBase,sheet_rows,frame_source
import json
from app.registry import by_code

class Intake(SyncBase):
    def begin(self,code,**kw):
        r=self.post('/do-moi',dict(code=code))
        self.assertEqual(r.status_code,200)
        with self.c.session_transaction() as sess: nonce=sess['intake'][2]
        data=dict(code=code,step='save',nonce=nonce,source='sheet',**kw)
        r=self.post('/do-moi',data)
        self.assertEqual(r.status_code,302)
        path=r.headers['Location']
        self.assertTrue(path.startswith('/do-moi/DO-'))
        self.assertEqual(self.c.get(path).status_code,200)
        self.assertEqual(self.post('/do-moi',data).headers['Location'],'/do-moi')
        return path.split('/')[-1]

    def test_repeat(self):
        self.admin()
        a=self.begin('p008-1',height_cm='170',weight_kg='65',male='0',htn='0',age='40')
        b=self.begin('P008-1',height_cm='',weight_kg='68,5')
        self.assertNotEqual(a,b)
        uid=self.q("SELECT id FROM users WHERE code='P008-1'")[0]['id']
        self.assertIn(a,self.c.get('/users/'+str(uid)).get_data(as_text=True))
        rows=self.q("SELECT * FROM users WHERE role='user'")
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]['height_cm'],rows[0]['weight_kg'],rows[0]['male']),(170,68.5,0))
        d=frame_source(sheet_rows(a,self.good,self.rng),sheet_rows(b,self.good,self.rng))
        self.patch_sheet(d.df)
        path='/do-moi/'+b
        self.post(path)
        self.assertIn('Xem kết quả',self.c.get(path).get_data(as_text=True))
        self.sync(d)
        ms=self.q('select * from measurements')
        self.assertEqual(len(ms),2)
        for m in ms:
            self.assertEqual(m['user_id'],rows[0]['id'])
            self.assertAlmostEqual(json.loads(m['result'])['clinical']['bmi'],(65 if m['session_id']==a else 68.5)/1.7**2,places=3)
        db=self.db()
        self.assertEqual(len(by_code(db)['P008-1']),2)
        db.close()
        self.assertEqual(len(self.q("select * from users where role='user'")),1)
    def test_unknown_and_invalid(self):
        self.admin()
        self.post('/do-moi',dict(code='TEST1'))
        with self.c.session_transaction() as s: nonce=s['intake'][2]
        self.assertEqual(self.post('/do-moi',dict(code='TEST1',step='save',nonce=nonce,height_cm='300')).status_code,200)
        self.sync(frame_source(sheet_rows('DO-0123456789ABCDEF',self.good,self.rng)))
        self.assertFalse(self.q("select * from users where role='user'"))
        self.assertEqual(self.states()['DO-0123456789ABCDEF'],'error')
    def test_access(self):
        self.admin()
        uid=self.make_user('patient1')
        response=self.c.post(f'/users/{uid}/measurements/new',data={'csrf_token':self.csrf(),'mode':'manual'})
        self.assertEqual(response.status_code,403)
        c=self.client_for('patient1')
        self.assertEqual(c.get('/do-moi').status_code,403)
        self.make_user('staff1',role='staff')
        c=self.client_for('staff1')
        self.assertEqual(c.get('/do-moi').status_code,200)
