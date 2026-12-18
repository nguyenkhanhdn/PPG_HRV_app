"""
Nạp dữ liệu minh họa (TOÀN BỘ LÀ TẠO SẴN, không phải người thật):
  1. 60 người giả lập × 2 lần đo từ data/Du_lieu_mau_nghiem_phap.xlsx (đặc trưng tính lại từ bảng nhịp)
  2. 1 tài khoản nhân viên y tế + 3 người dùng minh họa có hồ sơ đầy đủ và 6 lần đo hằng tháng
     (sinh bằng bộ tạo sẵn PPG ghi ở 10 Hz, đi qua toàn bộ chuỗi xử lý tín hiệu) để xem xu hướng/dự báo.
Dữ liệu mẫu KHÔNG chiếm số thứ tự "Người bệnh N" – người bệnh thật từ Google Sheet vẫn là Người bệnh 1, 2, 3…
Xóa dữ liệu mẫu: python scripts/renumber_patients.py --xoa-du-lieu-mau

Chạy:  python scripts/seed_demo.py
"""
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from app import create_app                                  # noqa: E402
from app.db import get_db                                   # noqa: E402
from app.ingest import from_beats                           # noqa: E402
from app import ai_service, notify, reference                # noqa: E402
from app.services import create_user, ensure_patient, profile_gaps, record_measurement    # noqa: E402
from ml import ppg_sim                                      # noqa: E402

DEMO_PASSWORD = os.environ.get('DEMO_PASSWORD', 'Demo@12345')
XLSX = os.path.join(ROOT, 'data', 'Du_lieu_mau_nghiem_phap.xlsx')
iso = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')

DEMOS = [  # tên đăng nhập, họ tên hiển thị, hồ sơ, traits, tổn thương TKTC tiềm ẩn A theo 6 lần đo, SI
    ('demo_an', 'Người dùng minh họa A', dict(birth_year=1991, male=1, height_cm=170, weight_kg=64, sbp=116, dm=0, htn=0),
     dict(hr=-2, hv=1.1, comp=0.9, eff=1.0), [0.06, 0.07, 0.06, 0.07, 0.06, 0.07], 6.0),
    ('demo_binh', 'Người dùng minh họa B', dict(birth_year=1974, male=0, height_cm=158, weight_kg=58, sbp=122, dm=1, htn=0),
     dict(hr=1, hv=1.0, comp=0.9, eff=1.0), [0.15, 0.22, 0.29, 0.36, 0.44, 0.52], 6.6),
    ('demo_chi', 'Người dùng minh họa C', dict(birth_year=1959, male=0, height_cm=155, weight_kg=63, sbp=158, dm=1, htn=1),
     dict(hr=3, hv=0.9, comp=0.85, eff=0.9), [0.62, 0.64, 0.66, 0.65, 0.68, 0.70], 9.0),
]


def main():
    app = create_app(dict(AUTO_SYNC_SECONDS=0))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    with app.app_context():
        db = get_db()
        if db.one("SELECT id FROM users WHERE username = 'yte01'"):
            print('Dữ liệu minh họa đã được nạp trước đó – bỏ qua.')
            return
        create_user(db, 'yte01', DEMO_PASSWORD, role='staff', full_name='Nhân viên y tế (minh họa)')

        # ---- 1. bộ dữ liệu mẫu
        n_s = 0
        if os.path.exists(XLSX):
            beats = pd.read_excel(XLSX, 'Beats')
            meta = pd.read_excel(XLSX, 'Features')[['session_id', 'participant_id', 'age_years', 'visit']]
            users = {}
            for sid, g in beats.groupby('session_id', sort=False):
                row = meta[meta.session_id == sid].iloc[0]
                pid = row.participant_id
                if pid not in users:          # dữ liệu mẫu: không chiếm số "Người bệnh N"
                    users[pid], _ = ensure_patient(db, pid, origin='seed', birth_year=now.year - int(row.age_years),
                                                   full_name=f'Người mẫu {pid}', is_synthetic=1,
                                                   notes='SYNTHETIC_PROTOCOL_V1 – không phải người thật')
                when = now - timedelta(days=7 * (2 - int(row.visit)), hours=int(pid[-3:]) % 9)
                record_measurement(db, users[pid], from_beats(g), 'seed', iso(when), session_id=sid)
                n_s += 1
            print(f'Đã nạp {len(users)} người giả lập, {n_s} phiên từ bộ dữ liệu mẫu.')

        # ---- 2. người dùng minh họa có xu hướng theo thời gian
        rng = np.random.default_rng(20261111)
        for username, name, prof, traits, A_seq, SI in DEMOS:
            uid = create_user(db, username, DEMO_PASSWORD, full_name=name, is_synthetic=1, origin='seed',
                              notes='Dữ liệu sinh bởi bộ tạo sẵn PPG – không phải người thật', **prof)
            u = db.one('SELECT * FROM users WHERE id = ?', [uid])
            for i, A in enumerate(A_seq):
                when = now - timedelta(days=30 * (len(A_seq) - 1 - i), hours=2)
                p = dict(age=when.year - prof['birth_year'], male=bool(prof['male']), A=A, SI=SI, height=prof['height_cm'] / 100)
                f, *_ = ppg_sim.simulate_session(p, rng, traits=traits)
                mid, st, res = record_measurement(db, u, f, 'seed', iso(when))
            # thông báo cho lần đo mới nhất để trang đầu có dữ liệu minh họa (phiên tín hiệu kém không được lưu)
            clean, _ = ai_service.clean_features(f)
            if mid is not None:
                notify.create(db, u, mid, None, clean, res.get('clinical') or {}, st, res, reference.current(db),
                              missing=profile_gaps(u))
            print(f'Đã tạo {username} với {len(A_seq)} lần đo.')
        print(f'\nTài khoản minh họa (mật khẩu: {DEMO_PASSWORD}): yte01 (nhân viên y tế), '
              + ', '.join(d[0] for d in DEMOS))


if __name__ == '__main__':
    main()
