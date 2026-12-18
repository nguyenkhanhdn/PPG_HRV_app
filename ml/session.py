"""
Chuẩn bị và phân tích MỘT phiên đo PPG thô theo quy trình 3 pha.

Đầu vào: bảng mẫu của một phiên với các cột
    t_ms          thời gian từ đầu phiên (ms); bước lấy mẫu tự nhận: 100 ms (10 Hz – 4.200 mẫu/phiên) hoặc 10 ms (100 Hz)
    phase         rest | deep_breathing | standing   (mốc chuyển pha lấy từ cột này)
    amplitude…    biên độ PPG (đơn vị tùy ý; số nguyên thô của cảm biến cũng được)

Các bước:
  1. đưa về lưới đều theo tần số gốc; mẫu thiếu hoặc bằng 0 (mất tín hiệu) được đánh dấu: ở 10 Hz bị bỏ qua khi khớp
     nhịp, ở 100 Hz được nội suy; khoảng trống dài làm các nhịp quanh đó bị loại
  2. tự nhận chiều sóng (đỉnh tâm thu hướng lên); đảo dấu nếu cảm biến cho sóng ngược
  3. kiểm tra độ dài từng pha
  4. Pha 1 – nghỉ: lọc, dò đỉnh (10 Hz: khớp nhịp mẫu độ phân giải 5 ms – xem ppg_sim.process_lowrate),
     so khớp nhịp mẫu để loại nhịp nhiễu → HRV, rung nhĩ, hình thái sóng
     Pha 2 – thở sâu 6 lần/phút: E–I, E/I theo từng chu kỳ 10 s kể từ mốc bắt đầu pha
     Pha 3 – đứng dậy: tỉ số 30:15 và mức tăng nhịp tim kể từ mốc đứng
"""
import numpy as np
import pandas as pd

from . import ppg_sim

FS = ppg_sim.FS
PHASE_ALIASES = {
    'rest': 'rest', 'nghi': 'rest', 'nghỉ': 'rest', 'pha1': 'rest', '1': 'rest', 'resting': 'rest',
    'deep_breathing': 'deep', 'deep': 'deep', 'breathing': 'deep', 'breath': 'deep', 'tho_sau': 'deep',
    'thở sâu': 'deep', 'tho sau': 'deep', 'pha2': 'deep', '2': 'deep', 'db': 'deep',
    'standing': 'stand', 'stand': 'stand', 'dung': 'stand', 'đứng': 'stand', 'dung_day': 'stand',
    'đứng dậy': 'stand', 'pha3': 'stand', '3': 'stand',
}
# độ dài tối thiểu (s) để tính được chỉ số của từng pha; chuẩn quy trình là 300 / 60 / 60
MIN_REST, MIN_DEEP, MIN_STAND = 120, 45, 40
STD_REST, STD_DEEP, STD_STAND = 300, 60, 60
MAX_DROPOUT = 0.20
MAX_GAP = 5            # số mẫu liên tiếp bị mất (≥ 50 ms ở 100 Hz) thì vùng đó bị coi là hỏng
STANDARD_STEPS = (5, 10, 20, 25, 40, 50, 100, 125, 200)   # bước lấy mẫu chuẩn (ms)
STD_SAMPLES_10HZ = 4200    # 420 s × 10 Hz – số mẫu chuẩn của một phiên ở 10 Hz


class SessionError(ValueError):
    """Phiên đo không phân tích được (thiếu cột, chưa đủ dữ liệu…)."""
    def __init__(self, msg, incomplete=False):
        super().__init__(msg)
        self.incomplete = incomplete          # True: phiên còn đang ghi / chưa đủ 3 pha → thử lại ở lần đồng bộ sau


def amplitude_column(df):
    for c in df.columns:
        if str(c).strip().lower().startswith(('amplitude', 'ppg', 'ir')) or str(c).strip().lower() in ('x', 'value', 'red'):
            return c
    return None


def _norm_phase(v):
    return PHASE_ALIASES.get(str(v).strip().lower())


def prepare(df):
    """Bảng mẫu thô → dict(x, bad, t_db, t_st, duration, info). Ném SessionError nếu không dùng được."""
    amp = amplitude_column(df)
    if amp is None or 't_ms' not in df.columns:
        raise SessionError('Thiếu cột t_ms hoặc cột biên độ (amplitude…).')
    d = pd.DataFrame(dict(t=pd.to_numeric(df['t_ms'], errors='coerce'), a=pd.to_numeric(df[amp], errors='coerce')))
    d['ph'] = df['phase'].map(_norm_phase) if 'phase' in df.columns else None
    d = d.dropna(subset=['t']).sort_values('t').drop_duplicates('t', keep='last')
    if len(d) < 2:
        raise SessionError('Phiên chưa có dữ liệu.', incomplete=True)
    step, fs = sampling_step(d['t'].to_numpy(float))
    idx = ((d['t'] - d['t'].iloc[0]) / step).round().astype(int).to_numpy()
    n = int(idx[-1]) + 1
    x = np.full(n, np.nan)
    x[idx] = d['a'].to_numpy(float)
    info = dict(n_samples=int(len(d)), duration_s=round(n / fs, 1), fs=fs, step_ms=step)

    # ---- mất tín hiệu: mẫu thiếu, NaN, hoặc 0 khi tín hiệu có nền dương (cảm biến trả 0 lúc rớt mẫu)
    finite = x[np.isfinite(x)]
    if len(finite) and finite.min() >= 0 and np.median(finite) > 0:
        x[x == 0] = np.nan
    if fs <= ppg_sim.LOW_FS_MAX:
        # lỗi kiểu thiết bị: mẫu bão hòa / bị làm tròn bội số 8192 → coi như mất mẫu (gai đơn lẻ xử lý ở bước tìm nhịp)
        x, rep = ppg_sim.repair_glitches(x, fs)
        info['device_fix'] = rep
    bad = ~np.isfinite(x)
    info['dropout_pct'] = round(100 * float(bad.mean()), 2)
    if bad.all():
        raise SessionError('Phiên không có mẫu hợp lệ.')
    missing = bad.copy()
    if bad.any():
        good_i = np.flatnonzero(~bad)
        x = np.interp(np.arange(n), good_i, x[good_i])
        # Khoảng trống ngắn nội suy/bỏ qua được; khoảng trống dài (≥ 50 ms ở 100 Hz, ≥ 3 mẫu ở tần số thấp)
        # coi là hỏng và các nhịp quanh đó bị loại.
        gap_min = MAX_GAP if fs > ppg_sim.LOW_FS_MAX else 3
        edges = np.diff(np.concatenate([[0], bad.astype(int), [0]]))
        starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
        long_gap = np.zeros(n, bool)
        for a, b in zip(starts, ends):
            if b - a >= gap_min:
                long_gap[a:b] = True
        info['long_gaps'] = int(sum(1 for a, b in zip(starts, ends) if b - a >= gap_min))
        bad = long_gap

    # ---- mốc chuyển pha
    ph = np.full(n, None, dtype=object)
    ph[idx] = d['ph'].to_numpy(object)
    has_phase = any(p is not None for p in ph)
    if has_phase:
        t_db = _first(ph, 'deep', fs)
        t_st = _first(ph, 'stand', fs)
        if t_db is None or t_st is None or t_st <= t_db:
            got = sorted({p for p in ph if p})
            raise SessionError('Phiên chưa đủ 3 pha (mới có: ' + (', '.join(
                {'rest': 'nghỉ', 'deep': 'thở sâu', 'stand': 'đứng'}[g] for g in got) or 'không rõ') +
                f'; {info["duration_s"]:.0f} s).', incomplete=True)
        info['phase_source'] = 'cột phase'
    else:
        t_db, t_st = float(STD_REST), float(STD_REST + STD_DEEP)
        info['phase_source'] = 'mặc định 300 s / 60 s / 60 s (không có cột phase)'
    dur = n / fs
    rest_s, deep_s, stand_s = t_db, t_st - t_db, dur - t_st
    info.update(rest_s=round(rest_s, 1), deep_s=round(deep_s, 1), stand_s=round(stand_s, 1))
    short = [f'{name} {v:.0f}/{need} s' for name, v, need in
             (('nghỉ', rest_s, MIN_REST), ('thở sâu', deep_s, MIN_DEEP), ('đứng', stand_s, MIN_STAND)) if v < need]
    if short:
        raise SessionError('Phiên chưa đủ dữ liệu: ' + ', '.join(short) + '.', incomplete=True)

    # ---- chiều sóng: PPG đúng chiều có đỉnh tâm thu nhọn hướng lên → phân bố lệch dương
    y = ppg_sim.filtfilt(ppg_sim.B_BP, ppg_sim.A_BP, x) if fs > ppg_sim.LOW_FS_MAX else ppg_sim.highpass(x, fs)
    lo, hi = np.percentile(y, [1, 99])
    yc = np.clip(y, lo, hi)
    yc = yc - yc.mean()
    skew = float(np.mean(yc ** 3) / (np.mean(yc ** 2) ** 1.5 + 1e-12))
    info['inverted'] = bool(skew < -0.1)
    if info['inverted']:
        x = -x
    return dict(x=x, bad=bad, missing=missing, fs=fs, t_db=float(t_db), t_st=float(t_st), duration=dur, info=info)


def sampling_step(t_ms):
    """
    Bước lấy mẫu (ms) và tần số (Hz) từ cột t_ms: trung vị hiệu thời gian liên tiếp, làm tròn về giá trị chuẩn gần nhất
    (100 Hz → 10 ms, 50 Hz → 20 ms, 25 Hz → 40 ms, 10 Hz → 100 ms…). Mẫu rớt (khoảng trống) không làm sai kết quả.
    """
    dt = np.diff(np.sort(np.asarray(t_ms, float)))
    dt = dt[dt > 0]
    if not len(dt):
        return 1000 // FS, FS
    med = float(np.median(dt))
    std = min(STANDARD_STEPS, key=lambda s: abs(s - med) / s)
    step = std if abs(std - med) / std < 0.15 else max(1, int(round(med)))
    return step, 1000.0 / step


def _first(ph, name, fs=FS):
    hit = np.flatnonzero(ph == name)
    return float(hit[0]) / fs if len(hit) else None


def analyze(df, height=None):
    """Phiên thô → (features, info). features dùng trực tiếp cho dịch vụ AI."""
    s = prepare(df)
    info = s['info']
    p = dict(height=height) if height else None
    if s['fs'] <= ppg_sim.LOW_FS_MAX:
        f = ppg_sim.process_lowrate_robust(s['x'], s['fs'], p, t_db=s['t_db'], t_st=s['t_st'], bad=s['bad'], missing=s['missing'])
    else:
        f = ppg_sim.process(s['x'], p, t_db=s['t_db'], t_st=s['t_st'], bad=s['bad'])
    f['dropout_pct'] = info['dropout_pct']
    notes = []
    if info['dropout_pct'] > 100 * MAX_DROPOUT:
        f['SQI'] = min(f.get('SQI') or 0.0, 0.5)       # mất tín hiệu quá nhiều → buộc đo lại
        notes.append(f'Mất tín hiệu {info["dropout_pct"]:.0f}% thời gian đo.')
    elif info['dropout_pct'] > 2:
        notes.append(f'Mất tín hiệu {info["dropout_pct"]:.1f}% số mẫu – khoảng trống ngắn được nội suy, nhịp trong khoảng trống dài bị loại.')
    for name, v, std in (('nghỉ', info['rest_s'], STD_REST), ('thở sâu', info['deep_s'], STD_DEEP), ('đứng', info['stand_s'], STD_STAND)):
        if v < std - 5:
            notes.append(f'Pha {name} chỉ dài {v:.0f} s (chuẩn {std} s).')
    if info['inverted']:
        notes.append('Sóng PPG ngược chiều – đã tự đảo dấu trước khi phân tích.')
    fix = info.get('device_fix') or {}
    if f.get('glitch_pct') or fix.get('glitch_pct'):
        notes.append(f'AI loại {f.get("glitch_pct", 0) + fix.get("glitch_pct", 0):.1f}% mẫu lỗi của thiết bị '
                     f'(gai đơn mẫu, bão hòa, giá trị bị làm tròn) rồi khớp lại nhịp mẫu.')
    if f.get('rejected_pct', 0) > 10:
        notes.append(f'{f["rejected_pct"]:.0f}% số nhịp bị loại do không khớp nhịp mẫu.')
    if s['fs'] == 10:
        from .phase_quality import evaluate
        info['phases'] = evaluate(s)
        from .phase_quality import technical
        info['quality_version'] = 'phase-070'
        info['technical'] = technical(f, info)
    info['notes'] = notes
    return f, info
