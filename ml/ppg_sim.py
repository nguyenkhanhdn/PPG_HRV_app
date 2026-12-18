"""
Bộ tạo sẵn quần thể ảo + xử lý tín hiệu PPG/HRV + trích đặc trưng.
(Dựng lại từ Phụ lục 4 của báo cáo đề tài.)

LƯU Ý: đây là DỮ LIỆU TỔNG HỢP để phát triển và kiểm thử thuật toán,
không phải dữ liệu bệnh nhân. Nhãn tham chiếu lấy từ tham số sinh lý "thật"
của bộ tạo sẵn.

Quy trình đo 7 phút: 5 phút nghỉ + 1 phút thở sâu 6 lần/phút + 1 phút đứng dậy.
"""
import numpy as np
from scipy.signal import butter, filtfilt, find_peaks, welch
from scipy.interpolate import CubicSpline
from scipy.ndimage import median_filter

FS = 100                              # tần số lấy mẫu PPG (Hz)
T_REST, T_DB, T_ST = 300, 60, 60      # thời lượng 3 pha (s)
sig = lambda z: 1 / (1 + np.exp(-z))
_trapz = getattr(np, "trapezoid", None) or np.trapz


# ------------------------------------------------------------ 1. QUẦN THỂ ẢO
def make_person(rng):
    age = rng.uniform(20, 80)
    male = rng.random() < 0.5
    bmi = np.clip(rng.normal(23 + 0.03 * (age - 20), 3.2), 16, 38)
    dm = rng.random() < sig(-4.2 + 0.05 * age + 0.12 * (bmi - 23))            # đái tháo đường
    dm_dur = rng.uniform(1, 20) if dm else 0.0
    htn = rng.random() < sig(-4.0 + 0.055 * age + 0.1 * (bmi - 23) + 0.5 * dm)  # tăng huyết áp
    sbp = rng.normal(115 + 0.35 * (age - 20) + (18 if htn else 0), 9)
    # tổn thương thần kinh tự chủ tiềm ẩn A (0: bình thường → 1: nặng)
    A = sig(-3.1 + 0.035 * (age - 20) + 1.6 * dm + 0.09 * dm_dur + 0.4 * htn + rng.normal(0, 0.7))
    # độ cứng động mạch (chỉ số cứng thật, m/s)
    SI = 5.2 + 0.06 * (age - 20) + 1.3 * htn + 0.8 * dm + 0.02 * (sbp - 120) + rng.normal(0, 1.3)
    SI = float(np.clip(SI, 4.5, 14))
    # nguy cơ biến chứng tim mạch (điểm nguy cơ tổng hợp giả định)
    z = (-5.0 + 0.045 * age + 0.45 * male + 0.8 * dm + 0.025 * (sbp - 120)
         + 0.5 * (SI - 8) + 2.4 * A + 0.04 * (bmi - 23) + rng.normal(0, 1.0))
    sbp_meas = sbp + rng.normal(0, 8)   # huyết áp đo 1 lần tại nhà (có sai số)
    return dict(age=age, male=male, bmi=bmi, dm=dm, dm_dur=dm_dur, htn=htn, sbp=sbp_meas,
                sbp_true=sbp, A=A, SI=SI, cvd_score=sig(z),
                height=rng.normal(1.68 if male else 1.57, 0.06))


def auto_class(A, rng=None):
    a = A + (rng.normal(0, 0.05) if rng is not None else 0)   # sai số phép đo chuẩn tham chiếu
    return 0 if a < 0.35 else (1 if a < 0.6 else 2)


# ------------------------------------------------------------ 2. CHUỖI RR "THẬT"
def rr_series(p, rng, traits=None):
    """traits (tùy chọn): đặc điểm cá nhân cố định {hr, hv, comp, eff} để tạo sẵn nhiều lần đo của CÙNG một người."""
    agef = np.clip(1.35 - 0.013 * (p['age'] - 20), 0.35, 1.4)
    hr_dev = rng.normal(0, 6)
    hv = np.exp(rng.normal(0, 0.35))     # khác biệt HRV giữa các cá nhân
    comp = rng.uniform(0.55, 1.05)       # mức độ làm đúng nghiệm pháp thở sâu
    eff = rng.uniform(0.7, 1.2)          # tốc độ đứng dậy
    if traits:                           # cùng một người: giữ đặc điểm, chỉ dao động nhẹ giữa các lần đo
        hr_dev = traits['hr'] + rng.normal(0, 1.5)
        hv = traits['hv'] * np.exp(rng.normal(0, 0.06))
        comp = float(np.clip(traits['comp'] + rng.normal(0, 0.03), 0.55, 1.05))
        eff = traits['eff']
    hr0 = 70 + 0.08 * (p['age'] - 50) + 9 * p['A'] + hr_dev
    rr0 = 60 / hr0
    a_hf = rr0 * 0.045 * hv * (1 - p['A']) ** 1.5 * agef + 0.003
    a_lf = rr0 * 0.035 * hv * (1 - 0.8 * p['A']) * agef + 0.003
    a_db = rr0 * 0.17 * hv ** 0.5 * comp * (1 - p['A']) ** 1.5 * agef + 0.004
    f_resp = rng.uniform(0.2, 0.33)
    ph = rng.uniform(0, 2 * np.pi, 3)
    T = T_REST + T_DB + T_ST
    tt = np.arange(0, T, 0.05)           # lưới 20 Hz để điều biến
    noise = np.cumsum(rng.normal(0, 1, len(tt)))
    noise -= np.convolve(noise, np.ones(400) / 400, 'same')
    noise *= 0.0006 * agef
    rr = rr0 + a_lf * np.sin(2 * np.pi * 0.1 * tt + ph[1]) + noise
    rest = tt < T_REST
    rr[rest] += a_hf * np.sin(2 * np.pi * f_resp * tt[rest] + ph[0])
    db = (tt >= T_REST) & (tt < T_REST + T_DB)
    rr[db] += a_db * np.sin(2 * np.pi * 0.1 * (tt[db] - T_REST) - np.pi / 2)   # thở sâu 6 lần/phút
    st = tt >= T_REST + T_DB
    ts = tt[st] - (T_REST + T_DB)
    d_tr = eff * 22 * (1 - 0.7 * p['A']) * np.clip(1.2 - 0.008 * (p['age'] - 20), 0.5, 1.2)
    d_ss = 10 + 4 * p['A']
    hr_st = (60 / rr0 + d_tr * (ts / 9) * np.exp(1 - ts / 9) + d_ss * (1 - np.exp(-ts / 25))
             - 0.6 * d_tr * (1 - p['A']) ** 1.3 * np.exp(-((ts - 21) / 6) ** 2))
    rr[st] = 60 / hr_st + a_hf * 0.6 * np.sin(2 * np.pi * f_resp * ts) + noise[st]
    beats, t = [], 0.3
    while t < T - 0.5:
        r = np.interp(t, tt, rr)
        beats.append(t)
        t += max(r, 0.3)
    return np.array(beats)


# ------------------------------------------------------------ 3. SÓNG PPG
def ppg_signal(p, beats, rng, artifact=False):
    n = int((T_REST + T_DB + T_ST) * FS)
    t = np.arange(n) / FS
    x = np.zeros(n)
    dT = 0.9 * p['height'] / p['SI']     # khoảng cách đỉnh tâm thu – tâm trương (s)
    RI = np.clip(0.35 + 0.045 * (p['SI'] - 6) + rng.normal(0, 0.03), 0.25, 0.95)
    ptt = rng.normal(0, 0.004, len(beats))   # dao động thời gian truyền sóng mạch
    for tb, j in zip(beats, ptt):
        c = tb + 0.18 + j
        i0, i1 = int((c - 0.25) * FS), int((c + 0.75) * FS)
        if i0 < 0 or i1 >= n:
            continue
        s = t[i0:i1]
        x[i0:i1] += (np.exp(-((s - c) / 0.055) ** 2) + RI * np.exp(-((s - c - dT) / 0.085) ** 2)
                     - 0.25 * np.exp(-((s - c + 0.16) / 0.1) ** 2))
    x += 0.15 * np.sin(2 * np.pi * 0.25 * t) + rng.normal(0, 0.02, n)   # trôi nền + nhiễu
    if artifact:                          # nhiễu chuyển động
        for _ in range(rng.integers(2, 6)):
            a0 = rng.integers(0, n - 800)
            L = rng.integers(300, 800)
            x[a0:a0 + L] += rng.normal(0, 0.8, L) + 1.5 * np.sin(2 * np.pi * rng.uniform(0.5, 3) * t[:L])
    return x, dT, RI


# ------------------------------------------------------------ 4. XỬ LÝ TÍN HIỆU
B_BP, A_BP = butter(3, [0.5, 8], btype='band', fs=FS)
BEAT_WIN = (-15, 30)                  # cửa sổ so khớp từng nhịp (mẫu)
BEAT_R_MIN = 0.9                      # ngưỡng tương quan với cửa sổ ngắn (tương đương r ≥ 0,8 của cửa sổ dài)


def detect_beats(x):
    y = filtfilt(B_BP, A_BP, x)
    pk, _ = find_peaks(y, distance=int(0.33 * FS), prominence=0.25 * np.percentile(np.abs(y), 95))
    pk = pk[(pk > 0) & (pk < len(y) - 1)]
    # nội suy parabol quanh đỉnh để tăng độ phân giải thời gian (< 10 ms)
    a, b, c = y[pk - 1], y[pk], y[pk + 1]
    d = (a - c) / (2 * (a - 2 * b + c) + 1e-12)
    return y, (pk + d) / FS, pk


def sqi_template(y, pk, w=(-25, 60)):
    """SQI: tương quan trung bình của từng nhịp với nhịp mẫu. Trả về (sqi, nhịp mẫu, r từng nhịp, chỉ số đỉnh dùng)."""
    keep = np.array([k for k in pk if k + w[0] >= 0 and k + w[1] < len(y)], dtype=int)
    if len(keep) < 5:
        return 0.0, None, None, keep
    segs = np.array([y[k + w[0]:k + w[1]] for k in keep])
    tpl = segs.mean(0)
    sc = segs - segs.mean(1, keepdims=True)
    tc = tpl - tpl.mean()
    r = (sc @ tc) / (np.sqrt((sc ** 2).sum(1)) * np.sqrt((tc ** 2).sum()) + 1e-12)
    return float(np.mean(r)), tpl, r, keep


def clean_intervals(tp, good=None):
    """
    Khoảng nhịp và mặt nạ hợp lệ. Một khoảng nhịp bị loại nếu lệch >25% trung vị cục bộ (ngoại tâm thu, sót đỉnh)
    hoặc nếu một trong hai nhịp giới hạn nó không khớp nhịp mẫu (good=False, r < 0,8).
    """
    ibi = np.diff(tp)
    if len(ibi) == 0:
        return ibi, np.zeros(0, bool)
    g = np.ones(len(ibi), bool) if good is None else (good[1:] & good[:-1])
    # trung vị trượt 7 nhịp: bám theo thay đổi sinh lý (thở sâu, đứng dậy) nhưng vẫn bắt được nhịp lệch đột ngột
    med = median_filter(ibi, size=7, mode='nearest')
    ok = (np.abs(ibi - med) < 0.25 * med) & (ibi > 0.3) & (ibi < 2.0) & g
    return ibi, ok


_NAN = float('nan')


def hrv_rest(tp, good=None):
    """HRV ngắn hạn của pha nghỉ. Trả về NaN nếu không đủ nhịp sạch (không bịa giá trị)."""
    keys = ['meanNN', 'SDNN', 'RMSSD', 'pNN50', 'lnLF', 'lnHF', 'LF_HF', 'SD1', 'SD2']
    ibi, ok = clean_intervals(tp, good)
    out = dict.fromkeys(keys, _NAN)
    out['RMSSD_mad'] = _NAN
    out['ectopic_pct'] = float(100 * (1 - ok.mean())) if len(ok) else 100.0
    out['n_nn'] = int(ok.sum())
    d = np.diff(ibi * 1000)[ok[1:] & ok[:-1]] if len(ibi) > 1 else np.zeros(0)
    if ok.sum() < 60 or len(d) < 40:
        return out
    nn = ibi[ok] * 1000
    tn = tp[1:][ok]
    rmssd = np.sqrt(np.mean(d ** 2))
    sdnn = nn.std()
    sd1 = np.sqrt(0.5) * np.std(d)
    # ước lượng bền của RMSSD (từ trung vị |hiệu khoảng nhịp|): lệch xa RMSSD → có vài khoảng nhịp sai thô
    out['RMSSD_mad'] = float(1.4826 * np.median(np.abs(d)))
    out.update(meanNN=float(nn.mean()), SDNN=float(sdnn), RMSSD=float(rmssd),
               pNN50=float(np.mean(np.abs(d) > 50) * 100), SD1=float(sd1),
               SD2=float(np.sqrt(max(2 * sdnn ** 2 - sd1 ** 2, 1e-6))))
    if tn[-1] - tn[0] >= 120:                      # phổ cần ít nhất 2 phút dữ liệu
        ti = np.arange(tn[0], tn[-1], 0.25)
        ri = CubicSpline(tn, nn)(ti) - nn.mean()
        f, P = welch(ri, fs=4, nperseg=min(256, len(ri)))
        mlf = (f >= 0.04) & (f < 0.15)
        mhf = (f >= 0.15) & (f < 0.4)
        lf = _trapz(P[mlf], f[mlf])
        hf = _trapz(P[mhf], f[mhf])
        out.update(lnLF=float(np.log(lf + 1)), lnHF=float(np.log(hf + 1)), LF_HF=float(lf / (hf + 1e-6)))
    return out


def deep_breathing(tp, t0, good=None, n_cycles=6):
    """Thở sâu 6 lần/phút: mỗi chu kỳ 10 s tính từ mốc bắt đầu pha t0. Cần ≥ 3 chu kỳ hợp lệ."""
    ibi, ok = clean_intervals(tp, good)
    tb = tp[1:]
    hr = 60 / ibi
    diffs, eis = [], []
    for c in range(n_cycles):
        m = ok & (tb >= t0 + 10 * c) & (tb < t0 + 10 * (c + 1))
        if m.sum() >= 4:
            diffs.append(hr[m].max() - hr[m].min())
            eis.append(ibi[m].max() / ibi[m].min())
    if len(diffs) < 3:
        return dict(EI_diff=_NAN, EI_ratio=_NAN, n_cycles=len(diffs))
    return dict(EI_diff=float(np.mean(diffs)), EI_ratio=float(np.mean(eis)), n_cycles=len(diffs))


def standing(tp, t0, good=None):
    """
    Đứng dậy tại mốc t0: tỉ số 30:15 = RR dài nhất (nhịp 25–35) / RR ngắn nhất (nhịp 10–20).
    Nhịp được đánh số từ mốc đứng và KHÔNG đánh số lại khi loại nhịp nhiễu.
    """
    ibi, ok = clean_intervals(tp, good)
    tb = tp[1:]
    after = np.where(tb >= t0)[0]
    base = ibi[(tb > t0 - 30) & (tb < t0) & ok]
    out = dict(r30_15=_NAN, dHR_stand=_NAN)
    if len(after) < 36:
        return out
    rr, k = ibi[after], ok[after]
    late, early, rise = rr[24:36][k[24:36]], rr[9:21][k[9:21]], rr[5:25][k[5:25]]
    if len(late) >= 4 and len(early) >= 4:
        out['r30_15'] = float(late.max() / early.min())
    if len(rise) >= 6 and len(base) >= 5:
        out['dHR_stand'] = float(60 / rise.min() - 60 / np.median(base))
    return out


def morphology(tpl, i_sys=None):
    """
    Hình thái sóng mạch: khoảng tâm thu–tâm trương ΔT, chỉ số phản xạ RI, b/a của đạo hàm bậc hai.
    tpl: nhịp mẫu 100 Hz, cửa sổ −250…+600 ms (đỉnh tâm thu quanh mẫu 25). i_sys: vị trí đỉnh đã biết (nếu có).
    """
    nan = dict(dT_ms=float('nan'), RI=float('nan'), b_a=float('nan'))
    s = tpl - tpl.min()
    s = s / (s.max() + 1e-12)
    if i_sys is None:
        i_sys = int(np.argmax(s))
    if i_sys < 3 or i_sys + 20 >= len(s):
        return nan
    d2 = np.gradient(np.gradient(s))
    seg = s[i_sys + 8:i_sys + 60]
    pk, _ = find_peaks(seg)
    if len(pk):
        i_dia = i_sys + 8 + pk[np.argmax(seg[pk])]
    else:   # không có đỉnh tâm trương rõ → dùng điểm uốn
        i_dia = i_sys + 8 + int(np.argmax(d2[i_sys + 8:i_sys + 60]))
    a_i = int(np.argmax(d2[:i_sys]))
    b_i = a_i + int(np.argmin(d2[a_i:i_sys + 1]))
    return dict(dT_ms=float((i_dia - i_sys) * 1000 / FS), RI=float(s[i_dia]),
                b_a=float(d2[b_i] / (d2[a_i] + 1e-9)))


def af_detect(ibi):
    """Luật nhẹ trên thiết bị: tỉ lệ khoảng nhịp lệch >15% trung vị > 0,18 VÀ entropy Shannon > 0,87."""
    ibi = np.asarray(ibi, float)
    n = len(ibi)
    if n < 40:
        return dict(AF_flag=False, irr_ratio=0.0, shannon=0.0)
    srt = np.sort(ibi)
    med = srt[n // 2]
    irr = float(np.mean(np.abs(ibi - med) > 0.15 * med))
    core = srt[8:n - 8]
    lo, hi = core[0], core[-1]
    b = np.clip(((core - lo) / (hi - lo + 1e-6) * 16).astype(int), 0, 15)
    p = np.bincount(b, minlength=16) / len(core)
    p = p[p > 0]
    she = float(-(p * np.log(p)).sum() / np.log(16))
    return dict(AF_flag=bool(irr > 0.18 and she > 0.87), irr_ratio=irr, shannon=she)


def features_from_peaks(tp, good=None, t_db=T_REST, t_st=T_REST + T_DB):
    """
    Đặc trưng HRV + nghiệm pháp + rung nhĩ từ thời điểm các đỉnh mạch (giây, tính từ đầu phiên).
    good: mặt nạ nhịp khớp nhịp mẫu; t_db, t_st: mốc bắt đầu pha thở sâu và pha đứng (giây).
    """
    tp = np.asarray(tp, float)
    good = np.ones(len(tp), bool) if good is None else np.asarray(good, bool)
    f = {}
    m = tp < t_db
    f.update(hrv_rest(tp[m], good[m]))
    m = (tp >= t_db - 2) & (tp < t_st)
    f.update(deep_breathing(tp[m], t_db, good[m]))
    m = tp >= t_st - 30
    f.update(standing(tp[m], t_st, good[m]))
    rest, g = tp[tp < t_db], good[tp < t_db]
    f.update(af_detect(np.diff(rest)[g[1:] & g[:-1]]) if len(rest) > 1 else af_detect([]))
    f['n_beats'] = int(len(tp))
    f['rejected_pct'] = float(100 * (1 - good.mean())) if len(good) else 100.0
    return f


def process(x, p=None, t_db=T_REST, t_st=T_REST + T_DB, bad=None):
    """
    Chuỗi xử lý đầy đủ từ tín hiệu PPG 100 Hz → gói đặc trưng.
      1. lọc thông dải 0,5–8 Hz, dò đỉnh, nội suy parabol
      2. so khớp nhịp mẫu: nhịp không khớp bị loại khỏi mọi phép tính; SQI phiên = r trung bình
      3. pha nghỉ → HRV, rung nhĩ, hình thái sóng; pha thở sâu → E–I; pha đứng → 30:15
    bad: mặt nạ mẫu hỏng (mất tín hiệu) – nhịp nằm trong vùng này bị loại.
    """
    y, tp, pk = detect_beats(x)
    q, tpl, r, keep = sqi_template(y, pk)
    # Quyết định loại từng nhịp dùng cửa sổ ngắn 450 ms quanh đỉnh: cửa sổ dài 850 ms của SQI phiên sẽ chứa cả
    # nhịp kế tiếp khi tim đập nhanh (pha đứng) và loại nhầm nhịp sạch.
    good = np.zeros(len(pk), bool)
    _, _, r_beat, keep_beat = sqi_template(y, pk, w=BEAT_WIN)
    if r_beat is not None:
        good[np.isin(pk, keep_beat)] = r_beat > BEAT_R_MIN
    if bad is not None and len(pk):
        near = np.convolve(bad.astype(float), np.ones(61), 'same') > 0     # ±0,3 s quanh vùng mất tín hiệu
        good &= ~near[pk]
        if r is not None:                                                    # nhịp trong vùng hỏng tính là r = 0
            q = float(np.mean(np.where(near[keep], 0.0, r)))
    f = dict(SQI=q)
    f.update(features_from_peaks(tp, good, t_db, t_st))
    segs = np.array([y[k - 25:k + 60] for k, g in zip(pk, good) if g and 25 <= k < t_db * FS - 60])
    if len(segs) > 5 or tpl is not None:
        f.update(morphology(segs.mean(0) if len(segs) > 5 else tpl))
        h = (p or {}).get('height')
        if h:
            f['SI_est'] = 0.9 * h / (f['dT_ms'] / 1000 + 1e-6)
    return f


def true_hrv(beats):
    rr = np.diff(beats[beats < T_REST]) * 1000
    d = np.diff(rr)
    return dict(RMSSD=float(np.sqrt(np.mean(d ** 2))), SDNN=float(rr.std()), meanNN=float(rr.mean()))


DEVICE_FS = 10          # tần số ghi của thiết bị hiện tại: 420 s × 10 Hz = 4.200 mẫu/phiên


def simulate_session(p, rng, artifact=False, traits=None, fs=DEVICE_FS, mode='avg', glitch=0.0):
    """
    Sinh một phiên đo cho người ảo p → (đặc trưng, nhịp thật, tín hiệu đã ghi ở fs, ΔT thật, RI thật).
    Sóng được dựng ở 100 Hz rồi ghi lại ở fs: mode='avg' lấy trung bình mỗi khối (cảm biến lấy trung bình mẫu),
    mode='sub' lấy 1 mẫu mỗi khối (không lọc chống chồng phổ).
    glitch > 0 (chỉ ở tần số thấp): thêm lỗi kiểu thiết bị với tỉ lệ gai này (kèm bão hòa, làm tròn 8192) trên thang
    số thô của cảm biến, rồi xử lý đúng như máy chủ: sửa lỗi → chuỗi 10 Hz chịu lỗi.
    """
    b = rr_series(p, rng, traits)
    x, dT, RI = ppg_signal(p, b, rng, artifact)
    if fs >= FS:
        return process(x, p), b, x, dT, RI
    k = int(round(FS / fs))
    xs = decimate_like_device(x, fs) if mode == 'avg' else x[::k]
    if not glitch:
        return process_lowrate_robust(xs, fs, p), b, xs, dT, RI
    raw = 50000 - 1600 * xs                       # thang số thô, sóng ngược chiều như cảm biến phản xạ
    raw = device_glitches(raw, rng, spike_frac=glitch, p3_amp=0.0)
    xr, _ = repair_glitches(raw, fs)
    miss = ~np.isfinite(xr)
    xr = np.interp(np.arange(len(xr)), np.flatnonzero(~miss), xr[~miss]) if miss.any() else xr
    edges = np.diff(np.concatenate([[0], miss.astype(int), [0]]))
    bad = np.zeros(len(xr), bool)
    for a_, b_ in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        if b_ - a_ >= 3:
            bad[a_:b_] = True
    return process_lowrate_robust(-xr, fs, p, bad=bad, missing=miss), b, -xr, dT, RI


def build_cohort(n=1200, seed=2026, progress=None, fs=DEVICE_FS, glitch_share=0.0):
    """
    Quần thể ảo → bảng đặc trưng. Ở 10 Hz: 70% phiên ghi kiểu lấy trung bình, 30% kiểu lấy 1 mẫu (đa dạng thiết bị).
    glitch_share: tỉ lệ phiên có lỗi kiểu thiết bị (gai 1–10% số mẫu) – để mô hình học trên đặc trưng đã qua bộ sửa lỗi.
    Tuổi rải đều 20–80 → đủ cả 3 nhóm thanh niên / trung niên / cao tuổi.
    """
    import pandas as pd
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        p = make_person(rng)
        art = rng.random() < 0.15
        mode = 'avg' if rng.random() < 0.7 else 'sub'
        gl = float(rng.uniform(0.01, 0.10)) if (fs < FS and rng.random() < glitch_share) else 0.0
        f, b, x, dT, RI = simulate_session(p, rng, art, fs=fs, mode=mode, glitch=gl)
        th = true_hrv(b)
        rows.append({**{k: (int(v) if isinstance(v, (bool, np.bool_)) else float(v)) for k, v in p.items()}, **f,
                     'auto_cls': auto_class(p['A'], rng), 'artifact': int(art), 'rec_mode': mode, 'glitch_in': gl,
                     'RMSSD_true': th['RMSSD'], 'SDNN_true': th['SDNN'], 'dT_true': dT * 1000, 'RI_true': RI})
        if progress and i % 100 == 0:
            progress(i)
    return pd.DataFrame(rows)


# ============================================================ 5. TÍN HIỆU TẦN SỐ THẤP (10 Hz – 4.200 mẫu/phiên)
# Ở 10 Hz mỗi mẫu cách nhau 100 ms, trong khi biến thiên nhịp tim chỉ vài chục ms: dò đỉnh trực tiếp (kể cả nội suy
# parabol hay spline) cho sai số thời điểm ~25 ms và làm RMSSD lệch hàng chục ms. Cách xử lý:
#   1. Dò đỉnh thô trên tín hiệu nội suy lên 100 Hz.
#   2. Dựng NHỊP MẪU độ phân giải 5 ms bằng "lấy mẫu thời gian tương đương": các nhịp rơi vào lưới 100 ms ở pha ngẫu
#      nhiên, nên gộp mẫu thô của hàng trăm nhịp theo thời gian tương đối với đỉnh sẽ phủ kín dạng sóng.
#   3. Khớp từng nhịp với nhịp mẫu (bình phương tối thiểu: hệ số × mẫu + hằng số + độ dốc) theo độ lệch thời gian
#      → thời điểm đỉnh chính xác cỡ vài ms; hệ số tương quan của phép khớp = chất lượng từng nhịp (SQI).
#   4. Lặp 2 lần (nhịp mẫu → thời điểm → nhịp mẫu).
LOW_FS_MAX = 50                       # tần số lấy mẫu ≤ giá trị này dùng chuỗi xử lý tần số thấp
LOW_BEAT_R_MIN = 0.95                 # ngưỡng tương quan từng nhịp (≈ 8 mẫu/nhịp nên cao hơn 100 Hz)
TPL_WIN = (-0.25, 0.60)               # cửa sổ nhịp mẫu quanh đỉnh (s)
TPL_BIN = 0.005                       # độ phân giải nhịp mẫu (s)
FIT_WIN = (-0.25, 0.55)               # cửa sổ khớp từng nhịp (s) – gần trọn một nhịp
SHIFTS = np.arange(-0.08, 0.0801, 0.002)


def highpass(x, fs, fc=0.5):
    b, a = butter(2, fc, btype='high', fs=fs)
    return filtfilt(b, a, x)


def upsample(x, fs, fs_out=FS):
    """Nội suy spline bậc ba lên fs_out (dùng cho dò đỉnh thô)."""
    t = np.arange(len(x)) / fs
    n = int(round(len(x) * fs_out / fs))
    return CubicSpline(t, x)(np.arange(n) / fs_out)


def _equiv_template(ts, ys, tau, gain=None, offs=None, min_cover=0.15, robust=False):
    """
    Nhịp mẫu từ mẫu thô của nhiều nhịp (thời gian tương đương), lưới 5 ms.
    Khi nhịp tim gần bội số của chu kỳ lấy mẫu (ví dụ 75 lần/phút ở 10 Hz) các nhịp rơi cùng pha nên lưới không được
    phủ kín: các ô trống được nội suy PCHIP từ các ô có dữ liệu (độ phân giải giảm về mức của tín hiệu gốc).
    """
    from scipy.interpolate import PchipInterpolator
    grid = np.arange(TPL_WIN[0], TPL_WIN[1] + 1e-9, TPL_BIN)
    acc = np.zeros(len(grid))
    cnt = np.zeros(len(grid))
    bins = [[] for _ in grid] if robust else None
    lo_all = np.searchsorted(ts, tau + TPL_WIN[0])
    hi_all = np.searchsorted(ts, tau + TPL_WIN[1])
    for k, t0 in enumerate(tau):
        lo, hi = lo_all[k], hi_all[k]
        if hi - lo < 3:
            continue
        v = ys[lo:hi]
        okv = np.isfinite(v)
        if okv.sum() < 3:
            continue
        rel_t = ts[lo:hi][okv]
        v = v[okv]
        if gain is not None:
            if not gain[k] > 0:
                continue
            v = (v - offs[k]) / gain[k]
        elif robust:
            # bỏ mẫu lệch nhất khi chuẩn hóa: một gai không làm co cả nhịp
            srt = np.sort(v)
            v = (v - np.median(v)) / (srt[-2] - srt[1] + 1e-12) if len(v) >= 5 else (v - v.min()) / (np.ptp(v) + 1e-12)
        else:
            v = (v - v.min()) / (np.ptp(v) + 1e-12)
        idx = np.clip(np.round((rel_t - t0 - TPL_WIN[0]) / TPL_BIN).astype(int), 0, len(grid) - 1)
        if robust:
            for i_, v_ in zip(idx, v):
                bins[i_].append(v_)
        np.add.at(acc, idx, v)
        np.add.at(cnt, idx, 1)
    ok = cnt > 0
    if ok.mean() < min_cover or ok.sum() < 6:
        return None
    vals = np.array([np.median(bins[i]) for i in np.flatnonzero(ok)]) if robust else acc[ok] / cnt[ok]
    if ok.mean() < 0.9:
        tpl = PchipInterpolator(grid[ok], vals, extrapolate=True)(grid)
    else:
        tpl = np.interp(grid, grid[ok], vals)
        k = max(1, int(round(0.02 / TPL_BIN)))                     # làm mượt nhẹ 20 ms
        tpl = np.convolve(np.pad(tpl, k, mode='edge'), np.ones(2 * k + 1) / (2 * k + 1), 'valid')
    return grid, tpl, float(ok.mean())


def _fit_beats(ts, ys, tau, grid, tpl):
    """
    Khớp từng nhịp với nhịp mẫu theo độ lệch thời gian (vector hóa). Với mỗi nhịp, cùng một tập mẫu quanh đỉnh thô;
    loại thành phần hằng số + xu hướng tuyến tính rồi lấy tương quan giữa mẫu đo và nhịp mẫu dịch đi d.
    → (thời điểm mới, r, hệ số khuếch đại, hằng số).
    """
    n = len(tau)
    new_tau, r_out = tau.copy(), np.zeros(n)
    gain, offs = np.full(n, np.nan), np.zeros(n)
    nsamp = np.zeros(n, int)
    # cửa sổ khớp co theo khoảng nhịp tại chỗ để không lấn sang nhịp kế (nhịp nhanh khi đứng dậy)
    rr = np.diff(tau)
    rr_next = np.concatenate([rr, rr[-1:]]) if len(rr) else np.full(n, 0.8)
    rr_prev = np.concatenate([rr[:1], rr]) if len(rr) else np.full(n, 0.8)
    rr_loc = np.clip(np.minimum(rr_next, rr_prev), 0.3, 2.0)
    w0 = -np.minimum(-FIT_WIN[0], 0.30 * rr_loc)
    w1 = np.minimum(FIT_WIN[1], 0.75 * rr_loc)
    lo_all = np.searchsorted(ts, tau + w0)
    hi_all = np.searchsorted(ts, tau + w1)
    step = SHIFTS[1] - SHIFTS[0]
    for k in range(n):
        lo, hi = lo_all[k], hi_all[k]
        if hi - lo < 4:
            continue
        tt = ts[lo:hi] - tau[k]
        yy = ys[lo:hi]
        fin = np.isfinite(yy)
        if fin.sum() < 4:            # nhịp nhanh (> 130 lần/phút) ở 10 Hz chỉ còn 4–5 mẫu mỗi nhịp
            continue
        tt, yy = tt[fin], yy[fin]
        nsamp[k] = len(tt)
        P = np.eye(len(tt)) - 1.0 / len(tt)                       # bỏ hằng số (tín hiệu đã lọc thông cao)
        yd = P @ yy
        M = np.interp(tt[None, :] - SHIFTS[:, None], grid, tpl)  # [độ lệch, mẫu]
        Md = M @ P.T
        num = Md @ yd
        den = np.sqrt((Md ** 2).sum(1) * (yd @ yd)) + 1e-12
        sc = np.where(num > 0, num / den, -1.0)
        i = int(np.argmax(sc))
        d = SHIFTS[i]
        if 0 < i < len(SHIFTS) - 1:
            a, b, c = sc[i - 1], sc[i], sc[i + 1]
            dd = a - 2 * b + c
            if dd < 0:
                d += float(np.clip(0.5 * (a - c) / dd, -0.5, 0.5)) * step
        g = num[i] / ((Md[i] ** 2).sum() + 1e-12)
        new_tau[k] = tau[k] + d
        r_out[k] = sc[i]
        gain[k] = g
        offs[k] = float(np.mean(yy - g * M[i]))
    return new_tau, r_out, gain, offs, nsamp


def r_threshold(nsamp):
    """Ngưỡng tương quan theo số mẫu của nhịp: ít mẫu (nhịp nhanh) thì tương quan dao động nhiều hơn."""
    return np.where(nsamp >= 7, LOW_BEAT_R_MIN, np.where(nsamp >= 5, LOW_BEAT_R_MIN - 0.02, LOW_BEAT_R_MIN - 0.04))


def refine_lowrate(x, fs, tp_coarse, missing=None, robust=False, diagnostics=None):
    """
    Thời điểm đỉnh chính xác + r từng nhịp + nhịp mẫu 100 Hz (cửa sổ −250…+600 ms) từ tín hiệu tần số thấp.
    missing: mặt nạ mẫu bị rớt – các mẫu này bị bỏ qua khi dựng nhịp mẫu và khi khớp (không dùng giá trị nội suy).
    """
    ys = highpass(x, fs)
    if missing is not None and missing.any():
        ys = ys.copy()
        ys[missing] = np.nan
    ts = np.arange(len(x)) / fs
    tau = np.asarray(tp_coarse, float)
    if len(tau) < 20:
        return tau, np.zeros(len(tau)), None
    gain = offs = None
    # tần số thấp: tương quan trên ~8 mẫu dễ cao, nên siết ngưỡng so với 100 Hz
    r = np.zeros(len(tau))
    best = None
    for it in range(3):
        T = _equiv_template(ts, ys, tau, None if robust else gain, offs, robust=robust)
        if T is None:
            if best is None:
                return tau, np.zeros(len(tau)), None
            break
        grid, tpl, _ = T
        # đặt đỉnh nhịp mẫu tại 0 để "thời điểm đỉnh" cùng nghĩa với chuỗi xử lý 100 Hz
        sel = (grid > -0.1) & (grid < 0.15)
        i = int(np.flatnonzero(sel)[np.argmax(tpl[sel])])
        sh = grid[i]
        if 0 < i < len(tpl) - 1:
            a, b, c = tpl[i - 1], tpl[i], tpl[i + 1]
            den = a - 2 * b + c
            if den < 0:
                sh += 0.5 * (a - c) / den * TPL_BIN
        tau = tau + sh
        tpl = np.interp(grid + sh, grid, tpl)
        tau, r, gain, offs, nsamp = _fit_beats(ts, ys, tau, grid, tpl)
        shape_score = float(np.clip(r, 0, 1).mean())
        # quy về cùng thang: r − ngưỡng(số mẫu) + ngưỡng chuẩn → so với LOW_BEAT_R_MIN ở mọi bước sau
        r = np.where(r > -1, r - r_threshold(nsamp) + LOW_BEAT_R_MIN, r)
        best = (tau, r, grid, tpl, gain.copy())
        gain = np.where(r > 0.95, gain, np.nan)          # nhịp mẫu lần sau chỉ dùng nhịp khớp tốt
    tau, r, grid, tpl, gain = best
    # nhịp có biên độ lệch xa trung vị (cử động, đặt lại ngón tay) → coi như không khớp
    accepted_gain = gain[(r > LOW_BEAT_R_MIN) & np.isfinite(gain)]
    g_med = np.median(accepted_gain) if accepted_gain.size else np.nan
    amp_ok = (gain > 0.6 * g_med) & (gain < 1.6 * g_med)
    before = r
    r = np.where(amp_ok, r, np.minimum(r, 0.0))
    if diagnostics is not None:
        diagnostics.update(shape_score=shape_score, amplitude_ok_pct=float(100*amp_ok.mean()), match_before=float(before.mean()), match_after=float(r.mean()),
                           penalized=int((before > r).sum()), candidates=int(len(r)))
    tau = phase_correct(tau, r > LOW_BEAT_R_MIN, fs)
    g100 = np.arange(-25, 60) / FS
    return tau, r, np.interp(g100, grid, tpl)


def phase_correct(tau, good, fs, harmonics=3, lam=1e-3):
    """
    Hiệu chỉnh sai lệch thời điểm phụ thuộc pha lấy mẫu. Ở tần số thấp, sai số thời điểm có dạng tuần hoàn theo vị trí
    của nhịp trên lưới mẫu (pha φ ∈ [0, 1)). Thời điểm nhịp thật không phụ thuộc φ, còn pha thay đổi gần như ngẫu nhiên
    giữa các nhịp, nên sai lệch b(φ) = Σ aₖ sin 2πkφ + bₖ cos 2πkφ được ước lượng bằng bình phương tối thiểu sao cho
    hiệu các khoảng nhịp liên tiếp nhỏ nhất (có điều chuẩn; khi nhịp khóa pha thì sai lệch là hằng số và không cần sửa).
    """
    tau = np.asarray(tau, float)
    if len(tau) < 60:
        return tau
    phi = np.mod(tau * fs, 1.0)
    B = np.column_stack([f(2 * np.pi * k * phi) for k in range(1, harmonics + 1) for f in (np.sin, np.cos)])
    rr = np.diff(tau)
    med = median_filter(rr, size=7, mode='nearest')
    okp = good[1:] & good[:-1] & (np.abs(rr - med) < 0.25 * med)
    # hiệu bậc hai của thời điểm = hiệu các khoảng nhịp liên tiếp
    ok2 = okp[1:] & okp[:-1]
    if ok2.sum() < 40:
        return tau
    D2 = lambda v: v[2:] - 2 * v[1:-1] + v[:-2]
    y = D2(tau)[ok2]
    X = np.column_stack([D2(B[:, j]) for j in range(B.shape[1])])[ok2]
    c = np.linalg.solve(X.T @ X + lam * len(y) * np.eye(X.shape[1]), X.T @ y)
    return tau - B @ c


def heart_period(y, win=20, fs=FS):
    """
    Chu kỳ tim (s) từ tín hiệu đã lọc: tự tương quan chuẩn hóa trên từng cửa sổ 20 s, lấy trung vị giữa các cửa sổ
    (bền với đoạn nhiễu), rồi chọn đỉnh đầu tiên trong 0,33–1,6 s đạt ≥ 70% đỉnh lớn nhất – tránh nhận bội số 2 của chu kỳ.
    """
    lo, hi = int(0.33 * fs), int(1.6 * fs)
    n = win * fs
    acs = []
    for i0 in range(0, len(y) - n + 1, n):
        seg = y[i0:i0 + n] - y[i0:i0 + n].mean()
        e = seg @ seg
        if e <= 0:
            continue
        ac = np.correlate(seg, seg, 'full')[n - 1:n - 1 + hi + 1] / e
        acs.append(ac)
    if not acs:
        return 0.8
    ac = np.median(np.array(acs), axis=0)
    pk, _ = find_peaks(ac[lo:hi + 1])
    if not len(pk):
        return (lo + int(np.argmax(ac[lo:hi + 1]))) / fs
    vals = ac[lo + pk]
    first = pk[np.flatnonzero(vals >= 0.7 * vals.max())[0]]
    return (lo + first) / fs


def coarse_beats(x, fs):
    """
    Dò đỉnh thô cho tín hiệu tần số thấp: nội suy lên 100 Hz, ước lượng chu kỳ tim bằng tự tương quan rồi đặt
    khoảng cách tối thiểu giữa hai đỉnh = 0,5 × chu kỳ nghỉ – tránh đếm sóng tâm trương thành một nhịp.
    """
    xu = upsample(x, fs)
    y = filtfilt(B_BP, A_BP, xu)
    period = heart_period(y)
    pk, _ = find_peaks(y, distance=max(int(0.5 * period * FS), int(0.3 * FS)),
                       prominence=0.25 * np.percentile(np.abs(y), 95))
    pk = pk[(pk > 0) & (pk < len(y) - 1)]
    a, b, c = y[pk - 1], y[pk], y[pk + 1]
    d = (a - c) / (2 * (a - 2 * b + c) + 1e-12)
    return (pk + d) / FS, period


def process_lowrate(x, fs, p=None, t_db=T_REST, t_st=T_REST + T_DB, bad=None, missing=None, max_miss_peak=0,
                    miss_win=(0.15, 0.15)):
    """
    Chuỗi xử lý cho PPG lấy mẫu tần số thấp (ví dụ 10 Hz – 4.200 mẫu/phiên 7 phút).
    bad: mặt nạ vùng hỏng (khoảng trống dài) – nhịp quanh đó bị loại; missing: mẫu bị rớt lẻ – bỏ qua khi khớp.
    """
    tp, _ = coarse_beats(x, fs)
    diag = {}
    tau, r, tpl = refine_lowrate(x, fs, tp, missing, diagnostics=diag)
    good = r > LOW_BEAT_R_MIN
    r_q = r.copy()
    if missing is not None and missing.any() and len(tau):
        # mẫu rớt sát đỉnh tâm thu (±150 ms) làm thời điểm đỉnh không tin cậy (có thể bám nhầm sóng tâm trương):
        # bỏ nhịp đó khỏi phép tính chỉ số, nhưng không tính là nhịp nhiễu trong SQI
        ts = np.arange(len(missing)) / fs
        cs = np.concatenate([[0], np.cumsum(missing)])
        lo = np.searchsorted(ts, tau - miss_win[0])
        hi = np.searchsorted(ts, tau + miss_win[1])
        good &= (cs[hi] - cs[lo]) <= max_miss_peak
    if bad is not None and len(tau):
        idx = np.clip(np.round(tau * fs).astype(int), 0, len(bad) - 1)
        span = int(np.ceil(0.3 * fs))
        near = np.convolve(bad.astype(float), np.ones(2 * span + 1), 'same') > 0
        good &= ~near[idx]
        r_q = np.where(near[idx], 0.0, r_q)
    order = np.argsort(tau)
    tau, good, r_q = tau[order], good[order], r_q[order]
    # bỏ đỉnh trùng (hai đỉnh thô hội tụ về cùng một nhịp)
    keep = np.r_[True, np.diff(tau) > 0.25][:len(tau)]
    tau, good, r_q = tau[keep], good[keep], r_q[keep]
    f = dict(SQI=float(np.clip(np.mean(r_q), 0, 1)) if len(r_q) else 0.0)
    f.update(features_from_peaks(tau, good, t_db, t_st))
    if tpl is not None:
        f.update(morphology(tpl, i_sys=25))
        h = (p or {}).get('height')
        if h and f['dT_ms'] == f['dT_ms']:
            f['SI_est'] = 0.9 * h / (f['dT_ms'] / 1000 + 1e-6)
    f.update(diag)
    f['fs'] = float(fs)
    return f


# ------------------------------------------------------------------ lỗi kiểu thiết bị (MAX30102 + ESP32) và sửa lỗi
SAT_LEVELS = (65535, 262143)        # bão hòa 16 bit / 18 bit
MASK_STEP = 8192                    # mất bit thấp khi ghép byte → giá trị tròn bội số 8192


def device_glitches(x, rng, spike_frac=0.12, p3_amp=0.25, sat_frac=0.004, mask_frac=0.004, scale=None):
    """
    Thêm lỗi giống dữ liệu thật trên Google Sheet vào sóng sạch (để huấn luyện / kiểm thử bộ sửa lỗi):
    gai đơn mẫu hướng xuống (biên độ 2–6 lần sóng mạch, dồn theo chu kỳ 3 mẫu), nhiễu tuần hoàn 3 mẫu,
    mẫu bão hòa 65535 và mẫu bị làm tròn về bội số 8192. x đã ở đơn vị thô của cảm biến.
    """
    y = x.astype(float).copy()
    n = len(y)
    amp = scale or (np.percentile(y, 95) - np.percentile(y, 5))
    if p3_amp:
        y += p3_amp * amp * np.tile(rng.normal(0, 1, 3), n // 3 + 1)[:n]
    if spike_frac:
        w = np.where(np.arange(n) % 3 == rng.integers(3), 2.0, 1.0)
        idx = rng.choice(n, int(spike_frac * n), replace=False, p=w / w.sum())
        y[idx] -= amp * rng.uniform(2, 6, len(idx))
    if sat_frac:
        y[rng.choice(n, int(sat_frac * n), replace=False)] = 65535
    if mask_frac:
        i = rng.choice(n, int(mask_frac * n), replace=False)
        y[i] = np.floor(y[i] / MASK_STEP) * MASK_STEP
    return y


def _rolling_median(x, w):
    from scipy.ndimage import median_filter
    return median_filter(x, size=w, mode='nearest')


def repair_glitches(x, fs):
    """
    Sửa lỗi kiểu thiết bị trên sóng tần số thấp TRƯỚC khi tìm nhịp. Mẫu lỗi được đặt NaN (về sau bị bỏ qua khi khớp
    nhịp, không bị nội suy thành sóng giả); nhiễu tuần hoàn fs/3 được lọc chặn. Trả (x đã sửa, thông tin).
      1. bão hòa (65535 / 262143) và giá trị tròn bội số 8192 khi xuất hiện nhiều hơn hẳn mức ngẫu nhiên;
    Gai đơn mẫu được tìm sau, bằng mô hình nhịp (find_glitches) vì ở 10 Hz đỉnh tâm thu thật cũng chỉ rộng 1 mẫu.
    """
    x = np.asarray(x, float).copy()
    n = len(x)
    info = dict(saturated=0, masked=0)
    fin = np.isfinite(x)
    sat = fin & np.isin(x, SAT_LEVELS)
    info['saturated'] = int(sat.sum())
    x[sat] = np.nan
    fin = np.isfinite(x)
    m8 = fin & (x > 0) & (np.mod(x, MASK_STEP) == 0)
    if m8.sum() >= max(5, 20 * fin.sum() / MASK_STEP):
        info['masked'] = int(m8.sum())
        x[m8] = np.nan
    info['glitch_pct'] = round(100 * (info['saturated'] + info['masked']) / max(n, 1), 1)
    return x, info


def _beat_model(n, fs, tau, tpl):
    """Sóng dựng lại từ nhịp mẫu đặt tại từng đỉnh (mỗi mẫu thuộc nhịp gần nhất)."""
    ts = np.arange(n) / fs
    g100 = np.arange(-25, 60) / FS
    m = np.zeros(n)
    tau = np.sort(tau)
    rr = np.diff(tau)
    for j in range(len(tau)):
        lo = np.searchsorted(ts, tau[j] - (0.5 * rr[j - 1] if j > 0 else 0.3))
        hi = np.searchsorted(ts, tau[j] + (0.5 * rr[j] if j < len(rr) else 0.5))
        m[lo:hi] = np.interp(ts[lo:hi] - tau[j], g100, tpl)
    return m


def _model_residual(x, xc, fs, tau, tpl, flagged):
    """Phần dư của sóng gốc so với mô hình nhịp (khuếch đại chung + nền trượt bền) → (phần dư, biên độ nhịp, độ lệch chuẩn bền)."""
    from scipy.ndimage import median_filter
    w = max(5, int(round(1.5 * fs)) | 1)
    m = _beat_model(len(x), fs, tau, tpl)
    base = median_filter(xc, w, mode='nearest')
    mm = m - median_filter(m, w, mode='nearest')
    ok = ~flagged
    yb = xc - base
    use = ok.copy()
    for _ in range(4):                       # khớp bền: bỏ mẫu lệch lớn (gai còn sót) rồi ước lượng lại khuếch đại
        g = float(np.sum(yb[use] * mm[use]) / (np.sum(mm[use] ** 2) + 1e-12))
        e = yb - g * mm
        s_ = 1.4826 * float(np.median(np.abs(e[ok]))) + 1e-12
        use = ok & (np.abs(e) < 3 * s_)
    res = (x - base) - g * mm
    amp = g * (np.percentile(mm, 98) - np.percentile(mm, 2))
    r_ok = res[ok]
    sd = 1.4826 * float(np.median(np.abs(r_ok - np.median(r_ok)))) + 1e-12
    return res, abs(amp), sd


def find_glitches(x, fs, missing=None, iters=4, return_model=False):
    """
    Tìm mẫu lỗi (gai, mẫu hỏng) bằng MÔ HÌNH NHỊP – ở 10 Hz đỉnh tâm thu thật cũng chỉ rộng 1 mẫu nên không thể
    lọc gai theo độ rộng. Lặp: tìm nhịp + dựng nhịp mẫu bền (trung vị) trên sóng đã chặn biên → dựng lại sóng →
    mẫu lệch khỏi mô hình hơn 0,8 biên độ nhịp (và 4 độ lệch chuẩn bền) là lỗi → bỏ, dựng lại. Bước cuối trả lại
    các mẫu khớp mô hình cuối cùng (tránh bỏ nhầm đỉnh thật). → mặt nạ lỗi.
    """
    from scipy.ndimage import percentile_filter
    n = len(x)
    miss = np.zeros(n, bool) if missing is None else missing.copy()
    w = int(5 * fs)
    lo = percentile_filter(x, 10, size=w, mode='nearest')
    hi = percentile_filter(x, 90, size=w, mode='nearest')
    span = hi - lo
    xc = np.clip(x, lo - 0.15 * span, hi + 0.15 * span)
    total = np.zeros(n, bool)
    state = None
    for _ in range(iters + 1):
        tp, _ = coarse_beats(xc, fs)
        tau, r, tpl = refine_lowrate(xc, fs, tp, miss | total, robust=True)
        if tpl is None or len(tau) < 20:
            return (np.zeros(n, bool), None) if return_model else np.zeros(n, bool)
        res, amp, sd = _model_residual(x, xc, fs, tau, tpl, miss | total)
        state = (res, amp, sd)
        if _ == iters:
            break
        new = (np.abs(res) > max(4 * sd, 0.8 * amp)) & ~total & ~miss
        total |= new
        idx = np.flatnonzero(~(miss | total))
        if len(idx) < n * 0.4:                  # quá nhiều mẫu lệch: không phải lỗi lẻ tẻ mà không có sóng mạch
            return (np.zeros(n, bool), None) if return_model else np.zeros(n, bool)
        xc = np.interp(np.arange(n), idx, x[idx])
        if new.sum() < 0.002 * n:
            break
    res, amp, sd = state
    mask = total & (np.abs(res) > max(5 * sd, 0.6 * amp))
    return (mask, x - res) if return_model else mask


MAX_MISS_PEAK = 0
GLITCH_TRIGGER_SQI = 0.90                # chỉ thử sửa gai khi phiên sẽ bị loại nếu xử lý thường


def process_lowrate_robust(x, fs, p=None, t_db=T_REST, t_st=T_REST + T_DB, bad=None, missing=None):
    """
    Phân tích 10 Hz chịu lỗi thiết bị: nếu tín hiệu chưa sạch (SQI < 0,97) thì tìm mẫu lỗi bằng mô hình nhịp
    (find_glitches), bỏ qua chúng và phân tích lại; dùng kết quả nào có SQI cao hơn.
    """
    f1 = process_lowrate(x, fs, p, t_db, t_st, bad, missing)
    f1['glitch_pct'] = 0.0
    if f1.get('SQI', 0) >= GLITCH_TRIGGER_SQI:
        return f1
    gl, model = find_glitches(x, fs, missing, return_model=True)
    if gl.mean() < 0.01 or model is None:     # không thấy dấu hiệu gai lỗi rõ → giữ kết quả thường
        return f1
    m2 = gl if missing is None else (missing | gl)
    # mẫu lỗi được thay bằng giá trị của MÔ HÌNH NHỊP (không nội suy thẳng): bộ lọc thông cao không “loang” đoạn
    # nội suy sang các mẫu thật bên cạnh, nên thời điểm đỉnh của nhịp lân cận không bị xô lệch
    x2 = np.where(m2, model, x)
    edges = np.diff(np.concatenate([[0], gl.astype(int), [0]]))
    b2 = np.zeros(len(x), bool) if bad is None else bad.copy()
    for a_, b_ in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        if b_ - a_ >= 3:
            b2[a_:b_] = True
    # chỉ dùng nhịp mà cả sườn lên lẫn đỉnh đều không có mẫu lỗi (−250…+350 ms): mẫu thiếu trong cửa sổ khớp làm
    # thời điểm đỉnh dao động, khiến RMSSD bị đẩy lên ở người HRV thấp
    f2 = process_lowrate(x2, fs, p, t_db, t_st, b2, m2, max_miss_peak=MAX_MISS_PEAK, miss_win=(0.25, 0.35))
    f2['glitch_pct'] = round(100 * float(gl.mean()), 1)
    return f2 if f2.get('SQI', 0) > f1.get('SQI', 0) else f1


def decimate_like_device(x, fs_out=10, fs_in=FS):
    """Tạo sẵn thiết bị ghi ở fs_out: lấy trung bình mỗi khối (như MAX30102 lấy trung bình mẫu)."""
    k = int(round(fs_in / fs_out))
    n = len(x) // k * k
    return x[:n].reshape(-1, k).mean(1)


def process_any(x, fs=FS, p=None, t_db=T_REST, t_st=T_REST + T_DB, bad=None, missing=None):
    if fs <= LOW_FS_MAX:
        return process_lowrate_robust(x, fs, p, t_db, t_st, bad, missing)
    return process(x, p, t_db, t_st, bad)


if __name__ == '__main__':
    import sys, time
    t0 = time.time()
    out = sys.argv[1] if len(sys.argv) > 1 else 'cohort_features.csv'
    df = build_cohort(progress=lambda i: print(i, round(time.time() - t0, 1), flush=True))
    df.to_csv(out, index=False)
    print(df[['age', 'A', 'SI', 'cvd_score', 'EI_diff', 'r30_15', 'RMSSD', 'RMSSD_true', 'dT_ms', 'dT_true', 'RI', 'SQI']].describe().round(2).T)
    print(df.auto_cls.value_counts().sort_index().tolist(), 'dm', df.dm.mean().round(3), 'htn', df.htn.mean().round(3))
