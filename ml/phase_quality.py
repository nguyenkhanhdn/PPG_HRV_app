"""Đánh giá kỹ thuật độc lập, không thay đổi đầu vào của mô hình."""
import numpy as np
from . import ppg_sim as p

LABELS = {'rest':'Nghỉ', 'deep':'Thở sâu', 'stand':'Đứng'}
LIMIT = 0.70

def evaluate(s):
    fs = s['fs']
    edges = [0, round(s['t_db']*fs), round(s['t_st']*fs), len(s['x'])]
    result = {}
    for key, a, b in zip(LABELS, edges, edges[1:]):
        x = s['x'][a:b]
        missing = s['missing'][a:b]
        lost = float(missing.mean())
        q = dict(samples=len(x), missing_pct=round(100*lost, 2), sqi=0.,
                 match=None, amplitude_pct=None, usable_pct=0., beats=0,
                 status='Thiếu tín hiệu', metrics={})
        result[key] = q
        if lost > 0.20 or np.ptp(x[~missing]) == 0:
            continue
        # Đặt mốc cục bộ để phép đo chỉ sử dụng nhịp trong pha tương ứng.
        duration = len(x)/fs
        db = duration if key=='rest' else 0.
        st = 0. if key=='stand' else duration
        try:
            f = p.process_lowrate(x, fs, t_db=db, t_st=st,
                                  bad=s['bad'][a:b], missing=missing)
        except (IndexError, ValueError, FloatingPointError, np.linalg.LinAlgError):
            q['status'] = 'Không khớp được mẫu'
            continue
        if not f.get('candidates') or not np.isfinite(f['SQI']):
            continue
        q.update(sqi=float(f['SQI']), match=float(f['shape_score']),
                 amplitude_pct=float(f['amplitude_ok_pct']),
                 usable_pct=100.-float(f['rejected_pct']), beats=int(f['n_beats']))
        fields = {'rest':('RMSSD','SDNN'), 'deep':('EI_diff','EI_ratio'),
                  'stand':('r30_15',)}[key]
        # Không xuất tỷ số đứng cục bộ vì thiếu nhịp bắc qua mốc chuyển tư thế.
        if key == 'stand':
            fields = ()
        if q['sqi'] < LIMIT:
            q['status'] = 'Cần kiểm tra'
        elif any(not np.isfinite(f[k]) for k in fields):
            q['status'] = 'Thiếu khoảng nhịp'
        else:
            q['status'] = 'Đạt SQI pha'
            q['metrics'] = {k:float(f[k]) for k in fields}
    return result

def summary(info):
    lines = []
    for k,q in info.get('phases',{}).items():
        def fmt(value, places=1):
            return '—' if value is None else f'{value:.{places}f}'.replace('.',',')
        lines.append(f"{LABELS[k]} · {q['status']} · SQI {fmt(q['sqi'],3)} · khớp {fmt(q['match'],3)}"
                     f" · biên độ trong khoảng {fmt(q['amplitude_pct'])}% · nhịp giữ {fmt(q['usable_pct'])}%"
                     f" · mất mẫu {fmt(q['missing_pct'])}%")
    return ('\n' + '\n'.join(lines)) if lines else ''


def technical(features, info):
    phases = info.get('phases') or {}
    if not phases:
        return None
    passed = sum(q['sqi'] >= LIMIT for q in phases.values())
    score = features.get('SQI')
    whole = bool(score is not None and np.isfinite(score) and score >= LIMIT)
    return dict(sqi=float(score or 0.), limit=LIMIT, count=passed, whole=whole, complete=whole and passed == 3,
                label=f"{passed}/3 pha có SQI ≥ 0,70 · SQI toàn phiên {'đạt' if whole else 'dưới'} mốc 0,70")
