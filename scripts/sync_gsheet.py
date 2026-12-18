"""
Đồng bộ Google Sheet từ dòng lệnh (khi không chạy máy chủ web, hoặc chạy bằng cron).
Máy chủ web đã tự đồng bộ mỗi 15 giây; hai cách chạy cùng lúc vẫn an toàn nhờ khóa đồng bộ trong CSDL.

  python scripts/sync_gsheet.py              # đồng bộ một lượt
  python scripts/sync_gsheet.py --loop 15    # lặp lại mỗi 15 giây
"""
import argparse
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app, gsheet      # noqa: E402
from app.db import get_db               # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--loop', type=float, default=0, help='Số giây giữa hai lượt (0 = chạy một lượt)')
args = ap.parse_args()
app = create_app(dict(AUTO_SYNC_SECONDS=0))
owner = f'cli:{socket.gethostname()}:{os.getpid()}'

while True:
    with app.app_context():
        rep = gsheet.sync(get_db(), app.config['TZ'], owner=owner)
    if rep['busy']:
        print(rep['at'], 'một lượt đồng bộ khác đang chạy – bỏ qua', flush=True)
    elif not rep['ok']:
        print(rep['at'], 'LỖI:', rep['error'], flush=True)
    else:
        print(rep['at'], f'{rep["n_sessions"]} phiên trên sheet, {len(rep["imported"])} phiên mới', rep['note'] or '', flush=True)
        for it in rep['imported']:
            print('   ', it['session_id'], '→', it['state'], flush=True)
    if not args.loop:
        break
    time.sleep(max(args.loop, 5))
