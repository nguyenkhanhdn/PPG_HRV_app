"""Kiểm thử lệnh đặt lại tài khoản quản trị."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import reset_admin                     # noqa: E402
from app import create_app             # noqa: E402
from app.db import Database            # noqa: E402


class ResetAdminTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.url = 'sqlite:///' + os.path.join(self.tmp.name, 't.db')
        os.environ['DATABASE_URL'] = self.url
        self.app = create_app(dict(DATABASE_URL=self.url, TESTING=True, SECRET_KEY='t'))

    def tearDown(self):
        os.environ.pop('DATABASE_URL', None)
        self.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            reset_admin.main(list(args))
        return out.getvalue()

    def login(self, user, pw):
        c = self.app.test_client()
        c.get('/login')
        with c.session_transaction() as s:
            tok = s['csrf']
        return c, c.post('/login', data=dict(username=user, password=pw, csrf_token=tok))

    def test_reset_locked_demoted_admin(self):
        db = Database(self.url)
        db.execute("UPDATE users SET role = 'staff', is_active = 0, password_hash = 'x' WHERE username = 'admin'")
        db.close()
        out = self.run_cli('--password', 'Reset#2026')
        self.assertIn('Đã đặt lại', out)
        c, r = self.login('admin', 'Reset#2026')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/change-password', c.get('/admin/users').headers['Location'])   # buộc đổi mật khẩu
        db = Database(self.url)
        u = db.one("SELECT role, is_active, can_login FROM users WHERE username = 'admin'")
        self.assertEqual(u, dict(role='admin', is_active=1, can_login=1))
        self.assertTrue(db.one("SELECT id FROM audit_log WHERE action = 'reset_admin'"))
        db.close()

    def test_random_password_and_new_account(self):
        out = self.run_cli('--username', 'quantri')
        self.assertIn('Đã tạo mới', out)
        pw = out.split('Mật khẩu tạm: ')[1].split()[0]
        self.assertGreaterEqual(len(pw), 8)
        self.assertEqual(self.login('quantri', pw)[1].status_code, 302)


if __name__ == '__main__':
    unittest.main()
