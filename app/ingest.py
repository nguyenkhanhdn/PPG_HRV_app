"""
Đọc dữ liệu đo từ tệp tải lên và chuyển thành gói đặc trưng.

Hỗ trợ:
  .json        – gói đặc trưng đã tính sẵn; 1 gói hoặc danh sách gói
  .csv/.xlsx   – bảng NHỊP (cột: phase, t_ms, interval_ms, [SQI], [session_id]) như sheet "Beats" của dữ liệu mẫu
               – hoặc sóng PPG thô (cột: t_ms, amplitude*, phase) dài 420 s như tab "PPG_10Hz" (10 Hz – 4.200 mẫu; 100 Hz cũng được)
Mỗi phiên trả về dict(features=..., session_id=..., kind=...).
"""
import io
import json

import numpy as np
import pandas as pd

from ml import ppg_sim
from ml import session as ppg_session


class IngestError(ValueError):
    pass


def from_beats(df):
    """Bảng nhịp của MỘT phiên → đặc trưng HRV + nghiệm pháp + rung nhĩ (không có hình thái sóng)."""
    df = df.sort_values('t_ms')
    sqi_all = float(df['SQI'].mean()) if 'SQI' in df else None
    if 'SQI' in df:
        df = df[df['SQI'] >= 0.8]                      # loại nhịp chất lượng kém
    t = df['t_ms'].to_numpy(float) / 1000.0
    if len(t) < 150 or t[-1] < 400:
        raise IngestError('Bảng nhịp quá ngắn – cần đủ 3 pha (nghỉ 300 s, thở sâu 60 s, đứng 60 s).')
    first = float(df['interval_ms'].iloc[0]) / 1000.0 if 'interval_ms' in df else float(np.median(np.diff(t)))
    tp = np.concatenate([[t[0] - first], t])
    f = ppg_sim.features_from_peaks(tp)
    f = {k: v for k, v in f.items() if k != 'rejected_pct'}
    if sqi_all is not None:
        f['SQI'] = sqi_all
    return f


def from_ppg(df):
    """Sóng PPG thô của một phiên (tự nhận tần số lấy mẫu) → đặc trưng, theo đúng chuỗi 3 pha dùng cho Google Sheet."""
    try:
        return ppg_session.analyze(df)[0]
    except ppg_session.SessionError as e:
        raise IngestError(str(e))


def _tables(name, data):
    low = name.lower()
    if low.endswith('.csv'):
        return {'csv': pd.read_csv(io.BytesIO(data))}
    if low.endswith(('.xlsx', '.xlsm')):
        return pd.read_excel(io.BytesIO(data), sheet_name=None)
    raise IngestError('Định dạng tệp không hỗ trợ (dùng .json, .csv hoặc .xlsx).')


def parse_upload(name, data, session_id=None, max_sessions=1):
    """Trả về danh sách phiên đọc được từ tệp."""
    if name.lower().endswith('.json'):
        try:
            obj = json.loads(data.decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError) as e:
            raise IngestError(f'Tệp JSON không hợp lệ: {e}')
        packets = obj if isinstance(obj, list) else [obj]
        if not all(isinstance(p, dict) for p in packets):
            raise IngestError('JSON phải là một gói đặc trưng hoặc danh sách gói.')
        return [dict(features=p, session_id=str(p.get('session_id') or p.get('id') or ''), kind='packet')
                for p in packets[:max_sessions]]
    out = []
    try:
        tables = _tables(name, data)
    except IngestError:
        raise
    except Exception as e:
        raise IngestError(f'Không đọc được tệp: {e}')
    for sheet, df in tables.items():
        cols = {str(c) for c in df.columns}
        if {'t_ms', 'phase'} <= cols and ('interval_ms' in cols or 'HR_BPM' in cols):
            groups = df.groupby('session_id', sort=False) if 'session_id' in cols else [('', df)]
            for sid, g in groups:
                if session_id and str(sid) != session_id:
                    continue
                out.append(dict(features=from_beats(g), session_id=str(sid), kind='beats'))
                if len(out) >= max_sessions:
                    return out
        elif 't_ms' in cols and ppg_session.amplitude_column(df) is not None and not out:
            if 'session_id' in cols:
                df = df[df['session_id'].astype(str) == (session_id or str(df['session_id'].iloc[0]))]
                if df.empty:
                    continue
            sid = str(df['session_id'].iloc[0]) if 'session_id' in cols else ''
            out.append(dict(features=from_ppg(df), session_id=sid, kind='ppg'))
    if not out:
        raise IngestError('Không tìm thấy bảng nhịp (phase, t_ms, interval_ms) hay sóng PPG (t_ms, amplitude) trong tệp'
                          + (f' cho phiên "{session_id}".' if session_id else '.'))
    return out
