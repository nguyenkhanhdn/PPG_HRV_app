"""
Giả lập thiết bị đo: sinh một phiên PPG tạo sẵn (420 s, ghi ở 10 Hz), chạy chuỗi xử lý tín hiệu
rồi gửi GÓI ĐẶC TRƯNG lên máy chủ qua HTTP – dùng để thử hệ thống khi chưa có phần cứng.

  python scripts/simulate_device.py --token <mã thiết bị> [--url http://127.0.0.1:5000] [--age 55] [--A 0.4] [--artifact]
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ml import ppg_sim  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--url', default='http://127.0.0.1:5000')
ap.add_argument('--token', required=True, help='Mã thiết bị (xem trang Hồ sơ)')
ap.add_argument('--age', type=float, default=50)
ap.add_argument('--A', type=float, default=0.15, help='Mức tổn thương thần kinh tự chủ giả lập 0..1')
ap.add_argument('--SI', type=float, default=7.5, help='Chỉ số cứng động mạch giả lập (m/s)')
ap.add_argument('--artifact', action='store_true', help='Thêm nhiễu chuyển động')
ap.add_argument('--seed', type=int, default=None)
a = ap.parse_args()

rng = np.random.default_rng(a.seed)
person = dict(age=a.age, male=True, A=a.A, SI=a.SI, height=1.65)
feats, *_ = ppg_sim.simulate_session(person, rng, artifact=a.artifact)
packet = {k: (bool(v) if isinstance(v, (bool, np.bool_)) else round(float(v), 4)) for k, v in feats.items()}
print('Gói đặc trưng gửi đi:', json.dumps(packet))
req = urllib.request.Request(a.url.rstrip('/') + '/api/v1/measurements', data=json.dumps(packet).encode(),
                             headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + a.token})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        print('Máy chủ trả về:', json.dumps(json.load(r), ensure_ascii=False, indent=1))
except urllib.error.HTTPError as e:
    print('Lỗi', e.code, e.read().decode())
