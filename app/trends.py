"""
Theo dõi xu hướng và dự báo ngắn hạn từ các lần đo của một người dùng.

Với mỗi chỉ số: hồi quy tuyến tính theo thời gian (cần ≥ 3 lần đo đạt chất lượng, trải ≥ 14 ngày),
ngoại suy 90 ngày. Đây là ngoại suy thống kê đơn giản để nhắc theo dõi, KHÔNG phải tiên lượng lâm sàng.
"""
import json
from datetime import datetime, timedelta

import numpy as np

HORIZON_DAYS = 90
# khóa → (nhãn, đơn vị, chiều "xấu": -1 giảm là xấu / +1 tăng là xấu, cận dưới, cận trên, số chữ số)
METRICS = {
    'p_cvd':   ('Nguy cơ tim mạch', '%', +1, 0, 100, 0),
    'RMSSD':   ('RMSSD', 'ms', -1, 0, 400, 0),
    'SDNN':    ('SDNN', 'ms', -1, 0, 400, 0),
    'EI_diff': ('E–I khi thở sâu', 'lần/phút', -1, 0, 80, 1),
    'r30_15':  ('Tỉ số 30:15', '', -1, 0.8, 2.5, 2),
    'HR':      ('Nhịp tim lúc nghỉ', 'lần/phút', +1, 30, 200, 0),
    'dT_ms':   ('ΔT sóng mạch', 'ms', -1, 50, 600, 0),
}


def parse_ts(s):
    return datetime.strptime(s[:19], '%Y-%m-%dT%H:%M:%S')


def series(measurements):
    """Danh sách lần đo (đã sắp theo thời gian tăng dần, status ok) → {khóa: [(datetime, giá trị)]}"""
    out = {k: [] for k in METRICS}
    for m in measurements:
        if m['status'] != 'ok':
            continue
        f = m['features'] if isinstance(m['features'], dict) else json.loads(m['features'])
        t = parse_ts(m['measured_at'])
        vals = {k: f.get(k) for k in ('RMSSD', 'SDNN', 'EI_diff', 'r30_15', 'dT_ms')}
        vals['p_cvd'] = m['p_cvd'] * 100 if m.get('p_cvd') is not None else None
        vals['HR'] = 60000 / f['meanNN'] if f.get('meanNN') else None
        for k, v in vals.items():
            if v is not None:
                out[k].append((t, float(v)))
    return out


def fit(points):
    """Hồi quy tuyến tính; trả về None nếu chưa đủ dữ liệu."""
    if len(points) < 3:
        return None
    t0 = points[0][0]
    x = np.array([(t - t0).total_seconds() / 86400 for t, _ in points])
    y = np.array([v for _, v in points])
    if x[-1] - x[0] < 14:
        return None
    slope, icpt = np.polyfit(x, y, 1)
    resid = y - (slope * x + icpt)
    sd = float(np.sqrt((resid ** 2).sum() / max(len(x) - 2, 1)))
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
    return dict(slope=float(slope), icpt=float(icpt), sd=sd, r2=r2, x_last=float(x[-1]), t0=t0)


def analyze(measurements):
    """Tổng hợp xu hướng: cho mỗi chỉ số → giá trị mới nhất, thay đổi, độ dốc/tháng, dự báo 90 ngày, nhận xét."""
    S = series(measurements)
    items, alerts = [], []
    for k, (label, unit, bad, lo, hi, nd) in METRICS.items():
        pts = S[k]
        if not pts:
            continue
        it = dict(key=k, label=label, unit=unit, digits=nd, n=len(pts), last=pts[-1][1],
                  points=[dict(t=t.strftime('%Y-%m-%d'), v=round(v, 3)) for t, v in pts])
        if len(pts) >= 2:
            it['delta'] = pts[-1][1] - pts[-2][1]
        fr = fit(pts)
        if fr:
            fx = fr['x_last'] + HORIZON_DAYS
            pred = float(np.clip(fr['slope'] * fx + fr['icpt'], lo, hi))
            fitted_last = fr['slope'] * fr['x_last'] + fr['icpt']
            it.update(slope_month=fr['slope'] * 30, forecast=pred, band=fr['sd'], r2=fr['r2'],
                      forecast_date=(fr['t0'] + timedelta(days=fx)).strftime('%Y-%m-%d'),
                      fitted_last=float(fitted_last))
            base = abs(fitted_last) or 1.0
            rel = (pred - fitted_last) / base
            # chỉ coi là xu hướng khi thay đổi dự báo vượt nhiễu giữa các lần đo
            significant = abs(pred - fitted_last) > max(fr['sd'], 1e-9) and abs(rel) >= 0.10
            if k == 'p_cvd':
                significant = abs(pred - fitted_last) > max(fr['sd'], 5)
            it['trend'] = 'stable'
            if significant:
                worse = (pred - fitted_last) * bad > 0
                it['trend'] = 'worse' if worse else 'better'
                d = 'giảm' if pred < fitted_last else 'tăng'
                if worse:
                    rate = f'{abs(it["slope_month"]):.{max(nd, 1)}f}'.replace('.', ',')
                    est = f'{pred:.{nd}f}'.replace('.', ',')
                    us = '%' if unit == '%' else ((' ' + unit) if unit else '')
                    per = ' điểm %' if unit == '%' else us
                    msg = (f'{label} đang {d} (khoảng {rate}{per} mỗi tháng); '
                           f'nếu tiếp diễn, sau {HORIZON_DAYS} ngày ước khoảng {est}{us}.')
                    alerts.append(dict(key=k, sev=1, text=msg))
            if k == 'p_cvd':
                for thr, name in ((50, 'CẦN KHÁM'), (30, 'THEO DÕI')):
                    if fitted_last < thr <= pred:
                        alerts.append(dict(key=k, sev=2, text=f'Nguy cơ tim mạch dự báo vượt ngưỡng {thr}% (mức {name}) '
                                                             f'trong khoảng {HORIZON_DAYS} ngày tới nếu xu hướng tiếp diễn.'))
                        break
        items.append(it)
    n_ok = max((len(v) for v in S.values()), default=0)
    return dict(items=items, alerts=alerts, n_ok=n_ok, horizon=HORIZON_DAYS,
                enough=any('forecast' in i for i in items))
