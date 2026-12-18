from unittest.mock import patch
from test_sync import SyncBase, frame_source, sheet_rows
from app import ai_service, gsheet
from app.db import Database
from ml import runtime

class RegistryRuntime(SyncBase):
    def test_models_and_mismatch(self):
        self.admin()
        ai_service.models.cache_clear()
        try:
            with patch.object(runtime.sklearn, '__version__','1.10.0'), patch.object(runtime.joblib,'load') as reader:
                page = self.c.get('/admin/models')
                self.assertEqual(page.status_code,200)
                self.assertIn('KHOI_DONG.bat',page.get_data(as_text=True))
                reader.assert_not_called()
        finally:
            ai_service.models.cache_clear()
        page=self.c.get('/admin/models')
        self.assertEqual(page.status_code,200)
        self.assertIn('F1 macro',page.get_data(as_text=True))

    def test_recover_rejected_and_waiting(self):
        self.admin()
        src=frame_source(*[sheet_rows(s,self.good[:1000],self.rng) for s in ['P10-1','P2-2','P2-1']])
        self.sync(src)
        db=Database(self.app.config['DATABASE_URL'])
        db.execute("UPDATE sheet_sessions SET state='rejected', user_id=NULL WHERE session_id='P10-1'")
        db.execute("DELETE FROM users WHERE code='P10-1'")
        db.execute("UPDATE users SET full_name='Tên riêng' WHERE code='P2-2'")
        db.execute("UPDATE users SET full_name='Người bệnh 1' WHERE code='P2-1'")
        db.create_schema()
        db.close()
        self.sync(src)
        self.sync(src)
        rows=self.q("SELECT u.code, u.full_name FROM users u JOIN sheet_sessions s ON s.user_id=u.id ORDER BY patient_no")
        self.assertEqual([(r['code'],r['full_name']) for r in rows],
                         [('P2-1','Người bệnh 01'),('P2-2','Tên riêng'),('P10-1','Người bệnh 04')])
        self.assertFalse(self.q('SELECT * FROM measurements'))
        self.assertFalse(self.q('SELECT * FROM notifications'))
        self.assertEqual(self.states()['P10-1'],'rejected')

    def test_review_only(self):
        self.admin()
        src=frame_source(sheet_rows('P012-3',self.good,self.rng))
        self.sync(src)
        with patch.object(gsheet,'open_source',return_value=(src,src.summary(),None)):
            page=self.post('/admin/gsheet',dict(action='review_phases',session_id='P012-3'))
            self.assertEqual(page.status_code,200)
            self.assertIn('SQI pha',page.get_data(as_text=True))
        self.assertEqual(len(self.q('SELECT * FROM measurements')),1)
