"""
Đồng bộ Google Sheet tự động chạy nền (mặc định mỗi 15 giây).

Mỗi tiến trình web chạy một luồng nền; khóa đồng bộ trong CSDL (gsheet.acquire_lease) bảo đảm tại một thời điểm chỉ
một lượt đồng bộ chạy, kể cả khi triển khai nhiều worker. Khi Google lỗi, khoảng chờ tăng gấp đôi (tối đa 5 phút) rồi
trở lại bình thường khi đồng bộ thành công. Quản trị viên bật/tắt và đổi chu kỳ ở trang Google Sheet (không cần khởi động lại).
"""
import logging
import os
import socket
import threading
import time

from . import gsheet
from .db import get_db

log = logging.getLogger('gsheet-sync')
MAX_BACKOFF = 300


def start(app):
    seconds = int(app.config.get('AUTO_SYNC_SECONDS') or 0)
    if seconds <= 0 or app.config.get('TESTING') or app.extensions.get('gsheet_sync'):
        return None
    t = threading.Thread(target=_loop, args=(app, seconds), name='gsheet-sync', daemon=True)
    app.extensions['gsheet_sync'] = t
    t.start()
    return t


def _loop(app, default_interval):
    owner = f'{socket.gethostname()}:{os.getpid()}'
    delay = 3                                          # lượt đầu chạy ngay sau khi khởi động
    while True:
        time.sleep(delay)
        try:
            with app.app_context():
                db = get_db()
                enabled, interval = gsheet.auto_settings(db, default_interval)
                if not enabled:
                    delay = interval
                    continue
                rep = gsheet.sync(db, app.config['TZ'], owner=owner)
            if rep['busy'] or rep['ok']:
                delay = interval
            else:
                delay = min(max(delay, interval) * 2, MAX_BACKOFF)
                log.warning('Đồng bộ Google Sheet lỗi: %s (thử lại sau %s s)', rep['error'], delay)
        except Exception:                              # không để luồng nền chết vì một lỗi bất ngờ
            log.exception('Lỗi trong lượt đồng bộ Google Sheet')
            delay = min(max(delay, default_interval) * 2, MAX_BACKOFF)
