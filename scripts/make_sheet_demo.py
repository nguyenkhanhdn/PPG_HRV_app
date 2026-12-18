"""
Tạo tệp CSV mẫu đúng định dạng tab PPG_10Hz của Google Sheet (dữ liệu TẠO SẴN) để thử luồng đồng bộ:
mở Google Sheet → Tệp → Nhập → tải tệp CSV này vào tab dữ liệu.

  python scripts/make_sheet_demo.py --code P001 --sessions 2 --out sheet_demo.csv

Mỗi phiên 4.200 dòng (420 s × 10 Hz, t_ms bước 100 ms): rest 0–300 s, deep_breathing 300–360 s, standing 360–420 s.
  --fs 100 để tạo dữ liệu 100 Hz (42.000 dòng) như định dạng cũ.
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ml import ppg_sim  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--code', default='P001', help='Mã người dùng')
ap.add_argument('--sessions', type=int, default=1)
ap.add_argument('--first', type=int, default=1, help='Số thứ tự phiên đầu tiên')
ap.add_argument('--age', type=float, default=45)
ap.add_argument('--A', type=float, default=0.15, help='Mức tổn thương thần kinh tự chủ giả lập 0..1')
ap.add_argument('--dropout', type=float, default=0.01, help='Tỉ lệ mẫu rớt về 0')
ap.add_argument('--out', default='sheet_demo.csv')
ap.add_argument('--seed', type=int, default=1)
ap.add_argument('--fs', type=int, default=10, help='Tần số ghi (Hz): 10 (mặc định) hoặc 100')
a = ap.parse_args()

rng = np.random.default_rng(a.seed)
person = dict(age=a.age, male=True, A=a.A, SI=7.5, height=1.65)
traits = dict(hr=0, hv=1.0, comp=0.9, eff=1.0)
frames = []
for k in range(a.sessions):
    x, _, _ = ppg_sim.ppg_signal(person, ppg_sim.rr_series(person, rng, traits), rng)
    if a.fs < ppg_sim.FS:
        x = ppg_sim.decimate_like_device(x, a.fs)
    t = np.arange(len(x)) * int(round(1000 / a.fs))
    amp = np.round(x * 4000 + 60000).astype(int)
    amp[rng.random(len(x)) < a.dropout] = 0
    phase = np.where(t < 300000, 'rest', np.where(t < 360000, 'deep_breathing', 'standing'))
    frames.append(pd.DataFrame(dict(session_id=f'{a.code}-{a.first + k}', t_ms=t, phase=phase, amplitude_AU=amp)))
pd.concat(frames).to_csv(a.out, index=False)
print(f'Đã ghi {a.out}: {a.sessions} phiên, {sum(len(f) for f in frames)} dòng.')
