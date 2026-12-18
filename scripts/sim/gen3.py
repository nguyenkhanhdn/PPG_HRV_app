"""Sinh 3 phiên PPG 10 Hz giả lập (thấp / bình thường / cao) với chuỗi nhịp tim điều khiển trực tiếp."""
import numpy as np, pandas as pd
from ml import ppg_sim as S

def beats(rng, hr, lf_ms, hf_ms, f_resp, db_ms, d_tr, overshoot, d_ss, noise_ms=4):
    T = 420; tt = np.arange(0, T, 0.05); rr0 = 60 / hr
    noise = np.cumsum(rng.normal(0, 1, len(tt))); noise -= np.convolve(noise, np.ones(400) / 400, 'same')
    noise = noise / (noise.std() + 1e-9) * noise_ms / 1000
    ph = rng.uniform(0, 2 * np.pi, 2)
    rr = rr0 + lf_ms / 1000 * np.sin(2 * np.pi * 0.1 * tt + ph[0]) + noise
    rest = tt < 300; rr[rest] += hf_ms / 1000 * np.sin(2 * np.pi * f_resp * tt[rest] + ph[1])
    db = (tt >= 300) & (tt < 360); rr[db] += db_ms / 1000 * np.sin(2 * np.pi * 0.1 * (tt[db] - 300) - np.pi / 2)
    st = tt >= 360; ts = tt[st] - 360
    hr_st = (hr + d_tr * (ts / 9) * np.exp(1 - ts / 9) + d_ss * (1 - np.exp(-ts / 25))
             - overshoot * np.exp(-((ts - 21) / 6) ** 2))
    rr[st] = 60 / hr_st + hf_ms / 1000 * 0.6 * np.sin(2 * np.pi * f_resp * ts) + noise[st]
    b, t = [], 0.3
    while t < T - 0.5:
        b.append(t); t += max(np.interp(t, tt, rr), 0.28)
    return np.array(b)

CASES = [  # mã phiên, mô tả, tham số nhịp tim, độ cứng động mạch SI, chiều cao
    ('P010-1', 'thấp', dict(hr=76, lf_ms=6, hf_ms=4, f_resp=0.25, db_ms=12, d_tr=6, overshoot=0.5, d_ss=6, noise_ms=3), 11.0, 1.62),
    ('P011-1', 'bình thường', dict(hr=70, lf_ms=45, hf_ms=28, f_resp=0.25, db_ms=110, d_tr=20, overshoot=14, d_ss=10), 6.0, 1.65),
    ('P012-1', 'cao', dict(hr=102, lf_ms=60, hf_ms=14, f_resp=0.25, db_ms=60, d_tr=34, overshoot=4, d_ss=14, noise_ms=3), 6.0, 1.70),
]

def make(sid, prm, SI, h, seed, base=50000, ac=1600):
    rng = np.random.default_rng(seed)
    b = beats(rng, **prm)
    x, _, _ = S.ppg_signal(dict(SI=SI, height=h), b, rng)
    amp = np.round(base - S.decimate_like_device(x) * ac).astype(int)     # như cảm biến: ngược chiều, nền ~50.000
    t = np.arange(len(amp)) * 100
    ph = np.where(t < 300000, 'rest', np.where(t < 360000, 'deep_breathing', 'standing'))
    return pd.DataFrame(dict(session_id=sid, t_ms=t, phase=ph, amplitude_AU=amp))
