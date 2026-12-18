"""
Đánh số lại danh mục người bệnh: Người bệnh 1, 2, 3… theo thứ tự phiên đo trên Google Sheet (session_id).

  python scripts/renumber_patients.py                    # đánh số lại
  python scripts/renumber_patients.py --xoa-du-lieu-mau  # xóa dữ liệu mẫu/tạo sẵn (seed_demo.py) rồi đánh số lại

Tên người bệnh còn mặc định "Người bệnh N" được đổi theo số mới; tên đã sửa tay giữ nguyên.
Cũng làm được từ giao diện: trang Người bệnh → nút "Đánh số lại" (quản trị viên).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app                         # noqa: E402
from app.db import Database, now_iso               # noqa: E402
from app.services import is_real_patient, renumber_patients   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description='Đánh số lại danh mục người bệnh')
    ap.add_argument('--xoa-du-lieu-mau', action='store_true', help='Xóa người bệnh mẫu/tạo sẵn và lần đo của họ')
    a = ap.parse_args(argv)
    app = create_app(dict(AUTO_SYNC_SECONDS=0))
    db = Database(app.config['DATABASE_URL'])
    try:
        if a.xoa_du_lieu_mau:
            demo = [u for u in db.query("SELECT * FROM users WHERE role = 'user'") if not is_real_patient(u)]
            for u in demo:
                db.execute('DELETE FROM notifications WHERE user_id = ?', [u['id']])
                db.execute('DELETE FROM measurements WHERE user_id = ?', [u['id']])
                db.execute('DELETE FROM users WHERE id = ?', [u['id']])
            db.execute("DELETE FROM users WHERE username = 'yte01' AND full_name = 'Nhân viên y tế (minh họa)'")
            print(f'Đã xóa {len(demo)} người bệnh mẫu và tài khoản nhân viên minh họa.')
        n = renumber_patients(db)
        db.insert('audit_log', dict(ts=now_iso(), actor='dòng lệnh', action='renumber_patients', detail=f'{n} người bệnh'))
        db.commit()
        for u in db.query("SELECT patient_no, code, full_name FROM users WHERE patient_no IS NOT NULL ORDER BY patient_no"):
            print(f'  {u["patient_no"]:>3}  {u["code"]:<12} {u["full_name"]}')
        print(f'Đã đánh số {n} người bệnh.')
    finally:
        db.close()


if __name__ == '__main__':
    main()
