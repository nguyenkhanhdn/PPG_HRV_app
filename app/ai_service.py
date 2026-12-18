"""
Dịch vụ AI: nhận gói đặc trưng của một phiên đo + hồ sơ lâm sàng → nhận định, giải thích, khuyến nghị.

  Mô hình A: chức năng thần kinh tự chủ 3 mức (rừng ngẫu nhiên)
  Mô hình B: xác suất nguy cơ biến chứng tim mạch cao (hồi quy logistic)
  Luật mức khuyến nghị (mục 3.3.3 của báo cáo):
     CẦN KHÁM    nếu nguy cơ tim mạch ≥ 50% hoặc rối loạn rõ hoặc nghi rung nhĩ
     THEO DÕI    nếu nguy cơ 30–50% hoặc rối loạn sớm
     BÌNH THƯỜNG còn lại

Kết quả mang tính TẦM SOÁT, không thay thế chẩn đoán của bác sĩ.
"""
import json
import math
import os
from functools import lru_cache

from ml import runtime
import pandas as pd

ML_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ml')
AUTO = ['Bình thường', 'Rối loạn sớm', 'Rối loạn rõ']
LEVELS = ['BÌNH THƯỜNG', 'THEO DÕI', 'CẦN KHÁM']
SQI_MIN = 0.90
GLITCH_MAX = 8.0          # % mẫu lỗi kiểu thiết bị đã được AI loại bỏ – vượt mức này kết quả không đủ tin cậy
REJECT_MAX = 30.0         # % nhịp bị loại khi phiên đã phải sửa lỗi
CONSIST_MAX = 1.6         # RMSSD / RMSSD bền tối đa ở phiên đã sửa lỗi (lớn hơn → còn khoảng nhịp sai thô)

# Nhãn, đơn vị và khoảng hợp lệ của từng đặc trưng (dùng cho nhập tay, hiển thị, kiểm tra dữ liệu)
FEATURES = {
    'SQI':       ('Chỉ số chất lượng tín hiệu', '', 0, 1),
    'meanNN':    ('Khoảng nhịp trung bình', 'ms', 300, 2000),
    'SDNN':      ('SDNN', 'ms', 0, 400),
    'RMSSD':     ('RMSSD', 'ms', 0, 400),
    'pNN50':     ('pNN50', '%', 0, 100),
    'lnLF':      ('ln(LF)', '', 0, 15),
    'lnHF':      ('ln(HF)', '', 0, 15),
    'LF_HF':     ('Tỉ số LF/HF', '', 0, 100),
    'SD1':       ('Poincaré SD1', 'ms', 0, 400),
    'SD2':       ('Poincaré SD2', 'ms', 0, 600),
    'EI_diff':   ('E–I khi thở sâu', 'lần/phút', 0, 80),
    'EI_ratio':  ('Tỉ số E/I', '', 1, 3),
    'r30_15':    ('Tỉ số 30:15 khi đứng dậy', '', 0.5, 3),
    'dHR_stand': ('Mức tăng nhịp tim khi đứng', 'lần/phút', -30, 90),
    'dT_ms':     ('ΔT tâm thu–tâm trương', 'ms', 50, 600),
    'RI':        ('Chỉ số phản xạ RI', '', 0, 1.5),
    'b_a':       ('Tỉ số b/a (SDPPG)', '', -5, 5),
}
GROUPS = [
    ('HRV lúc nghỉ (5 phút)', ['meanNN', 'SDNN', 'RMSSD', 'pNN50', 'lnLF', 'lnHF', 'LF_HF', 'SD1', 'SD2']),
    ('Nghiệm pháp Ewing rút gọn', ['EI_diff', 'EI_ratio', 'r30_15', 'dHR_stand']),
    ('Hình thái sóng PPG', ['dT_ms', 'RI', 'b_a']),
]
FACTOR_LABEL = {
    'age': 'Tuổi', 'male': 'Giới nam', 'bmi': 'BMI', 'sbp': 'Huyết áp tâm thu', 'dm': 'Đái tháo đường',
    'htn': 'Tăng huyết áp', 'SI_est': 'Chỉ số cứng động mạch (ước lượng)',
    **{k: v[0] for k, v in FEATURES.items()},
}


@lru_cache(maxsize=1)
def models():
    path = os.path.join(ML_DIR, 'models.joblib')
    return runtime.load(path)


@lru_cache(maxsize=1)
def metrics():
    try:
        with open(os.path.join(ML_DIR, 'metrics.json')) as fh:
            return json.load(fh)
    except OSError:
        return {}


def vn(x, nd=0):
    """Định dạng số kiểu Việt Nam (dấu phẩy thập phân)."""
    return f'{x:.{nd}f}'.replace('.', ',')


def _num(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def clean_features(raw):
    """Chuẩn hóa gói đặc trưng (từ thiết bị / nhập tay / tệp): giữ khóa đã biết, ép kiểu, kiểm tra khoảng."""
    f, errors = {}, []
    for k, (label, unit, lo, hi) in FEATURES.items():
        v = _num(raw.get(k))
        if v is None:
            continue
        if not lo <= v <= hi:
            errors.append(f'{label} = {v:g} nằm ngoài khoảng hợp lệ [{lo:g}; {hi:g}]')
            continue
        f[k] = v
    af = raw.get('AF_flag')
    f['AF_flag'] = bool(af) and str(af).strip().lower() not in ('0', 'false', 'none', '')
    for k in ('n_beats', 'irr_ratio', 'shannon', 'ectopic_pct', 'rejected_pct', 'dropout_pct', 'n_nn', 'n_cycles',
              'glitch_pct', 'RMSSD_mad'):
        if _num(raw.get(k)) is not None:
            f[k] = _num(raw.get(k))
    return f, errors


def quality_issue(f):
    """Lý do phiên không đủ chất lượng để tính chỉ số (None nếu đạt). Phiên không đạt bị loại khỏi dữ liệu."""
    sqi = f.get('SQI')
    if sqi is not None and sqi < SQI_MIN:
        return (f'SQI {vn(sqi, 3)} < {vn(SQI_MIN, 2)}. Chưa đủ điều kiện phân tích AI. '
                'Cần kiểm tra dạng sóng, biên độ và dữ liệu thu. SQI không xác định được nguyên nhân cử động.')
    gp = f.get('glitch_pct') or 0
    if gp > GLITCH_MAX or (gp > 0 and (f.get('rejected_pct') or 0) > REJECT_MAX):
        return (f'Tín hiệu có quá nhiều mẫu lỗi của thiết bị ({vn(gp, 1)}% mẫu bị AI loại, '
                f'{vn(f.get("rejected_pct") or 0, 0)}% nhịp không dùng được) – kết quả không đủ tin cậy, cần đo lại.')
    rm, rmad = f.get('RMSSD'), f.get('RMSSD_mad')
    if gp > 0 and rm is not None and rmad is not None and rm > CONSIST_MAX * rmad + 3:
        return (f'AI tự kiểm tra: sau khi sửa lỗi thiết bị, chuỗi khoảng nhịp còn sai lệch thô (RMSSD {vn(rm, 0)} ms so với '
                f'ước lượng bền {vn(rmad, 0)} ms) – kết quả không đủ tin cậy, cần đo lại.')
    return None


def clinical_from_user(user, at_year):
    """Hồ sơ lâm sàng của người dùng tại thời điểm đo → 6 đặc trưng lâm sàng (None nếu chưa khai)."""
    age = at_year - user['birth_year'] if user.get('birth_year') else None
    bmi = None
    if user.get('height_cm') and user.get('weight_kg'):
        bmi = user['weight_kg'] / (user['height_cm'] / 100) ** 2
    return dict(age=age, male=user.get('male'), bmi=bmi, sbp=user.get('sbp'), dm=user.get('dm'), htn=user.get('htn'),
                height_m=(user['height_cm'] / 100) if user.get('height_cm') else None)


def age_ref(age, key):
    """Khoảng tham chiếu (p5, trung vị, p95) của người bình thường cùng nhóm tuổi trong quần thể tạo sẵn."""
    ref = models()['ref']
    dec = str(int(min(max(age if age is not None else 50, 20), 79) // 10 * 10))
    return ref.get(dec, {}).get(key)


def ewing_fixed(f):
    ei, r = f.get('EI_diff'), f.get('r30_15')
    if ei is None or r is None:
        return None
    a = 0 if ei >= 15 else (1 if ei > 10 else 2)
    b = 0 if r >= 1.04 else (1 if r > 1.00 else 2)
    return max(a, b)


def explain(f, clin, specs=None):
    """Giải thích bằng ngôn ngữ dễ hiểu: các chỉ số lệch khỏi ngưỡng tham chiếu."""
    from . import reference
    age, notes = clin.get('age'), []
    specs = reference.personalize(specs or reference.current(), age, clin.get('male'))
    st = lambda key, v: reference.status_of(v, specs[key])

    def low(key):
        return f.get(key) is not None and st(key, f[key]) in ('low', 'border_low')

    def basis(key):
        sp = specs[key]
        return f" ({sp['basis']})" if sp.get('age_based') else ''

    if f.get('AF_flag'):
        notes.append(dict(sev=2, key='AF', text='Nhịp không đều – nghi rung nhĩ, cần làm điện tâm đồ để xác định. '
                                               'Khi nhịp không đều, các chỉ số HRV không còn phản ánh đúng thần kinh tự chủ.'))
    if low('EI_diff'):
        notes.append(dict(sev=2 if f['EI_diff'] <= 5 else 1,
                          key='EI_diff',
                          text=f"Chênh nhịp tim khi thở sâu (E–I) {vn(f['EI_diff'], 1)} lần/phút – thấp"
                               + (f" so với tuổi (ngưỡng dưới {reference.nice(specs['EI_diff']['norm_lo'])}{basis('EI_diff')})"
                                  if specs['EI_diff'].get('age_based') else '')))
    if f.get('r30_15') is not None and st('r30_15', f['r30_15']) in ('low', 'border_low'):
        notes.append(dict(sev=2 if st('r30_15', f['r30_15']) == 'low' else 1, key='r30_15',
                          text=f"Tỉ số 30:15 = {vn(f['r30_15'], 2)} – đáp ứng nhịp tim khi đứng dậy yếu"))
    if f.get('RMSSD') is not None and (f['RMSSD'] < 15 and not specs['RMSSD'].get('age_based') or low('RMSSD')):
        notes.append(dict(sev=1, key='RMSSD',
                          text=f"RMSSD {vn(f['RMSSD'])} ms – biến thiên nhịp tim thấp"
                               + (' so với tuổi' if specs['RMSSD'].get('age_based') else '') + basis('RMSSD')
                               + ' (hoạt động phó giao cảm giảm)'))
    if low('SDNN') and not any(n['key'] == 'RMSSD' for n in notes):
        notes.append(dict(sev=1, key='SDNN', text=f"SDNN {vn(f['SDNN'])} ms – biến thiên nhịp tim toàn phần thấp"
                                                  + (' so với tuổi' if specs['SDNN'].get('age_based') else '') + basis('SDNN')))
    if f.get('dT_ms') is not None and st('dT_ms', f['dT_ms']) == 'low':
        notes.append(dict(sev=1, key='dT_ms',
                          text=f"Sóng phản xạ đến sớm (ΔT {vn(f['dT_ms'])} ms) – gợi ý tăng độ cứng động mạch"))
    if f.get('meanNN'):
        hr = 60000 / f['meanNN']
        if st('HR', hr) == 'high':
            notes.append(dict(sev=1, key='HR', text=f'Nhịp tim lúc nghỉ {hr:.0f} lần/phút – nhanh'))
        elif st('HR', hr) == 'low':
            notes.append(dict(sev=0, key='HR', text=f'Nhịp tim lúc nghỉ {hr:.0f} lần/phút – chậm (có thể bình thường ở người tập luyện)'))
    if f.get('dHR_stand') is not None and st('dHR_stand', f['dHR_stand']) == 'high':
        notes.append(dict(sev=1, key='dHR_stand', text=f"Nhịp tim tăng {vn(f['dHR_stand'])} lần/phút khi đứng dậy – tăng nhiều"))
    if clin.get('sbp') is not None and st('sbp', clin['sbp']) in ('high', 'border_high'):
        notes.append(dict(sev=1 if st('sbp', clin['sbp']) == 'high' else 0, key='sbp',
                          text=f"Huyết áp tâm thu tự đo {vn(clin['sbp'])} mmHg – "
                               + ('cao' if st('sbp', clin['sbp']) == 'high' else 'bình thường cao')))
    if clin.get('bmi') is not None and st('bmi', clin['bmi']) in ('high', 'border_high'):
        notes.append(dict(sev=0, key='bmi', text=f"BMI {vn(clin['bmi'], 1)} – "
                                                 + ('béo phì' if st('bmi', clin['bmi']) == 'high' else 'thừa cân')
                                                 + ' (phân loại cho người châu Á)'))
    return notes


def contributions(row, raw_row=None):
    """Đóng góp của từng yếu tố vào điểm nguy cơ của mô hình B (hồi quy logistic): β·(x−TB)/ĐLC."""
    M = models()
    out = []
    for c in M['colsB']:
        x = row.get(c)
        if x is None:
            continue
        z = M['B_coef'][c] * (float(x) - M['B_mean'][c]) / M['B_scale'][c]
        out.append(dict(key=c, label=FACTOR_LABEL.get(c, c), value=float((raw_row or row)[c]), effect=z))
    out.sort(key=lambda d: -abs(d['effect']))
    return [d for d in out if abs(d['effect']) >= 0.08][:6]


def recommend(level, cls, p_cvd, f, clin, notes):
    """Khuyến nghị cho người dùng theo mức và theo từng phát hiện."""
    rec = []
    if f.get('AF_flag'):
        rec.append('Đi khám tim mạch sớm để làm điện tâm đồ (ECG) xác định nhịp không đều. '
                   'Nếu có hồi hộp, khó thở, đau ngực, choáng – đến cơ sở y tế ngay.')
    if level == 'CẦN KHÁM':
        rec.append('Nên đến trạm y tế hoặc phòng khám chuyên khoa (tim mạch / nội tiết) trong vòng 1–2 tuần '
                   'để được đánh giá đầy đủ; mang theo kết quả các lần đo.')
    elif level == 'THEO DÕI':
        rec.append('Chưa cần khám gấp. Đo lại sau 2–4 tuần trong cùng điều kiện (cùng giờ, ngồi nghỉ 5 phút trước đo) '
                   'và trao đổi với nhân viên y tế nếu kết quả không cải thiện.')
    else:
        rec.append('Kết quả trong giới hạn bình thường. Duy trì lối sống lành mạnh và đo lại định kỳ 3–6 tháng/lần.')
    if cls is not None and cls >= 1:
        rec.append('Chức năng thần kinh tự chủ có dấu hiệu suy giảm: nên được bác sĩ đánh giá bằng bộ nghiệm pháp Ewing '
                   'đầy đủ' + (' – đặc biệt quan trọng ở người đái tháo đường (tầm soát biến chứng CAN).' if clin.get('dm') else '.'))
        rec.append('Đứng dậy từ từ, tránh thay đổi tư thế đột ngột; uống đủ nước; báo bác sĩ nếu hay chóng mặt khi đứng.')
    if p_cvd is not None and p_cvd >= 0.3:
        rec.append('Kiểm soát các yếu tố nguy cơ tim mạch: đo huyết áp tại nhà đều đặn, giảm muối, không hút thuốc, '
                   'vận động vừa sức ít nhất 150 phút/tuần, kiểm tra đường huyết và mỡ máu định kỳ.')
    if any(n['key'] == 'dT_ms' for n in notes):
        rec.append('Dấu hiệu tăng độ cứng động mạch: nên kiểm tra huyết áp, mỡ máu; trao đổi với bác sĩ về đánh giá mạch máu.')
    if clin.get('sbp') is not None and clin['sbp'] >= 140:
        rec.append('Huyết áp tự đo cao: đo lại 2 lần/ngày trong 7 ngày và mang sổ theo dõi đến trạm y tế.')
    if clin.get('dm'):
        rec.append('Người đái tháo đường: tuân thủ điều trị, kiểm soát đường huyết/HbA1c và đo lại định kỳ để theo dõi xu hướng HRV.')
    if clin.get('bmi') is not None and clin['bmi'] >= 23:
        rec.append('Giảm cân về mức BMI 18,5–22,9 giúp cải thiện huyết áp và biến thiên nhịp tim.')
    return rec


def analyze(features, clin, specs=None):
    """
    features: gói đặc trưng đã qua clean_features(); clin: kết quả clinical_from_user().
    Trả về (status, result): status = 'ok' | 'retake'.
    """
    M = models()
    f = dict(features)
    res = dict(model_origin=M.get('data_origin'), warnings=[])
    sqi = f.get('SQI')
    issue = quality_issue(f)
    if issue:
        res['error'] = issue
        return 'retake', res
    gp = f.get('glitch_pct') or 0
    if gp > 0:
        res['warnings'].append(f'AI đã tự loại {vn(gp, 1)}% mẫu lỗi của thiết bị (gai, bão hòa) trước khi tính chỉ số – '
                               'độ chính xác HRV giảm (sai số RMSSD có thể tới khoảng 10 ms); nên đo lại khi có điều kiện để xác nhận.')
    if sqi is None:
        res['warnings'].append('Không có chỉ số chất lượng tín hiệu (SQI) – không kiểm soát được chất lượng phiên đo.')

    # ----- ghép thông tin lâm sàng
    row = {c: clin.get(c) for c in ('age', 'male', 'bmi', 'sbp', 'dm', 'htn')}
    missing_clin = [FACTOR_LABEL[c] if c != 'male' else 'Giới' for c, v in row.items() if v is None]
    row.update({k: v for k, v in f.items() if k in FEATURES})
    if f.get('dT_ms'):
        height = clin.get('height_m') or (1.68 if clin.get('male') else 1.57)
        row['SI_est'] = 0.9 * height / (f['dT_ms'] / 1000)
        res['SI_est'] = row['SI_est']
    # giá trị ngoài phạm vi dữ liệu huấn luyện → đưa về biên để mô hình không ngoại suy quá xa
    raw_row, clipped = dict(row), []
    for c, (lo, hi) in M.get('clip', {}).items():
        v = row.get(c)
        if v is not None and not lo <= v <= hi:
            row[c] = min(max(v, lo), hi)
            span = hi - lo
            if v < lo - 0.1 * span or v > hi + 0.1 * span:
                clipped.append(FACTOR_LABEL.get(c, c))
    if clipped:
        res['warnings'].append('Giá trị nằm ngoài phạm vi dữ liệu huấn luyện của mô hình (' + ', '.join(clipped)
                               + ') – mô hình dùng giá trị biên, độ tin cậy giảm.')
    need_A = [c for c in M['colsA_lite'] if c != 'age']
    missing_A = [c for c in need_A if row.get(c) is None]
    missing_morph = [c for c in ('dT_ms', 'RI', 'b_a') if row.get(c) is None]
    if row['age'] is None:
        res['warnings'].append('Chưa có tuổi – mô hình cần tuổi để hiệu chỉnh và bảng so chuẩn đang dùng ngưỡng chung; kết quả kém tin cậy. Bổ sung tuổi trong hồ sơ người bệnh.')

    # ----- Mô hình A: thần kinh tự chủ
    cls, pA = None, None
    if len(missing_A) <= 3:
        if missing_clin:
            XA = pd.DataFrame([{c: row.get(c) for c in M['colsA_lite']}]).astype(float)
            pA = M['A_lite'].predict_proba(XA)[0].tolist()
            res['model_A'] = 'rút gọn (tuổi + HRV + nghiệm pháp)'
        else:
            XA = pd.DataFrame([{c: row.get(c) for c in M['colsA']}]).astype(float)
            pA = M['A'].predict_proba(XA)[0].tolist()
            res['model_A'] = 'đầy đủ (19 đặc trưng)'
        cls = int(max(range(3), key=lambda k: pA[k]))
        if missing_A:
            res['warnings'].append('Thiếu một số chỉ số HRV/nghiệm pháp (' + ', '.join(FACTOR_LABEL[c] for c in missing_A)
                                   + ') – đã thay bằng giá trị trung vị, độ tin cậy giảm.')
    else:
        res['warnings'].append('Thiếu quá nhiều chỉ số HRV/nghiệm pháp – không đánh giá được chức năng thần kinh tự chủ.')

    # ----- Mô hình B: nguy cơ tim mạch
    XB = pd.DataFrame([{c: row.get(c) for c in M['colsB']}]).astype(float)
    pB = float(M['B'].predict_proba(XB)[0, 1])
    if missing_clin:
        res['warnings'].append('Hồ sơ lâm sàng chưa đầy đủ (' + ', '.join(missing_clin) + ') – nguy cơ tim mạch được ước lượng '
                               'với giá trị trung vị thay thế, độ tin cậy giảm. Hãy cập nhật hồ sơ.')
    if missing_morph:
        res['warnings'].append('Phiên đo không có đặc trưng hình thái sóng PPG (ΔT, RI, b/a) – nguy cơ tim mạch chỉ dựa trên '
                               'lâm sàng, HRV và nghiệm pháp.')
    af = bool(f.get('AF_flag'))
    if af and cls is not None:
        res['warnings'].append('Có cờ nghi rung nhĩ: phân loại thần kinh tự chủ chỉ mang tính tham khảo.')

    level = ('CẦN KHÁM' if (pB >= 0.5 or cls == 2 or af)
             else 'THEO DÕI' if (pB >= 0.3 or cls == 1) else 'BÌNH THƯỜNG')
    notes = explain(f, clin, specs)
    ef = ewing_fixed(f)
    res.update(auto_class=cls, auto=AUTO[cls] if cls is not None else None, p_auto=pA, p_cvd=pB, af_flag=af,
               level=level, notes=[n['text'] for n in notes], note_items=notes,
               contributions=contributions(row, raw_row), ewing_fixed=ef,
               recommendations=recommend(level, cls, pB, f, clin, notes),
               clinical={k: v for k, v in clin.items()}, missing_clinical=missing_clin)
    return 'ok', res
