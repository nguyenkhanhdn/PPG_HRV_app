"""
Đặt lại tài khoản quản trị (khi quên mật khẩu, bị khóa, hoặc lỡ hạ quyền/xóa admin cuối cùng).
Chạy trực tiếp trên máy chủ, cùng biến DATABASE_URL với ứng dụng web.

  python scripts/reset_admin.py                         # tài khoản 'admin', sinh mật khẩu tạm ngẫu nhiên
  python scripts/reset_admin.py --password 'Moi#2026x'  # tự đặt mật khẩu tạm (≥ 8 ký tự)
  python scripts/reset_admin.py --username quantri      # tài khoản khác; chưa có thì tạo mới

Sau khi chạy: tài khoản là Quản trị, đang hoạt động, được phép đăng nhập, và PHẢI đổi mật khẩu ở lần đăng nhập kế tiếp.
Mọi phiên đăng nhập cũ của tài khoản này bị đăng xuất. Dữ liệu người bệnh và lần đo không bị ảnh hưởng.
"""
import argparse
import os
import secrets
import sys

from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app                        # noqa: E402
from app.db import Database, now_iso              # noqa: E402
from app.services import ValidationError, create_user   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description='Đặt lại tài khoản quản trị')
    ap.add_argument('--username', default='admin')
    ap.add_argument('--password', help='Mật khẩu tạm (bỏ trống = sinh ngẫu nhiên)')
    a = ap.parse_args(argv)
    pw = a.password or secrets.token_urlsafe(9)
    if len(pw) < 8:
        sys.exit('Mật khẩu cần ít nhất 8 ký tự.')

    app = create_app(dict(AUTO_SYNC_SECONDS=0))
    db = Database(app.config['DATABASE_URL'])
    try:
        u = db.one('SELECT * FROM users WHERE lower(username) = lower(?)', [a.username])
        if u:
            db.update('users', u['id'], dict(password_hash=generate_password_hash(pw), role='admin', is_active=1,
                                             can_login=1, must_change_pw=1))
            action = 'Đã đặt lại'
        else:
            try:
                create_user(db, a.username, pw, role='admin', full_name='Quản trị hệ thống', must_change_pw=1)
            except ValidationError as e:
                sys.exit(f'Không tạo được tài khoản: {e}')
            action = 'Đã tạo mới'
        db.insert('audit_log', dict(ts=now_iso(), actor='dòng lệnh', action='reset_admin', detail=a.username))
        db.commit()
    finally:
        db.close()
    print(f'{action} tài khoản quản trị "{a.username}".')
    print(f'Mật khẩu tạm: {pw}')
    print('Đăng nhập rồi đổi mật khẩu ngay. Nếu vừa nhập sai nhiều lần, chờ 5 phút hoặc khởi động lại máy chủ web.')


if __name__ == '__main__':
    main()
