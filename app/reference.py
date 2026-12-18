"""
Bảng chỉ số tham chiếu: nguồn ngưỡng DUY NHẤT dùng cho trang giới thiệu, đánh giá từng chỉ số (thấp / giới hạn /
bình thường / cao), thông báo sau đồng bộ và phần giải thích của AI.

Mỗi chỉ số có tối đa 4 mốc (đều có thể để trống):
    norm_lo, norm_hi   khoảng bình thường [norm_lo; norm_hi] (gồm cả hai đầu)
    low_cut            ≤ low_cut  → THẤP; nằm giữa low_cut và norm_lo → GIỚI HẠN
    high_cut           ≥ high_cut → CAO;  nằm giữa norm_hi và high_cut → GIỚI HẠN
Không có low_cut thì < norm_lo là THẤP; không có high_cut thì > norm_hi là CAO.

Quản trị viên có thể chỉnh ngưỡng (lưu ở bảng settings, khóa 'reference_overrides'); giá trị mặc định ở đây.
"""
import json
import math
from copy import deepcopy

# Kết luận hiển thị cho người dùng chỉ có 3 mức: Thấp (cam) – Bình thường (xanh) – Cao (cam).
# status_of() vẫn phân biệt "giới hạn" (giữa khoảng bình thường và mốc bất thường rõ) để AI nhấn mạnh mức độ,
# nhưng khi kết luận, giới hạn dưới gộp vào Thấp và giới hạn trên gộp vào Cao.
STATUS = {
    'low':         ('Thấp', 'orange'),
    'border_low':  ('Thấp', 'orange'),
    'normal':      ('Bình thường', 'green'),
    'border_high': ('Cao', 'orange'),
    'high':        ('Cao', 'orange'),
    'na':          ('Không đánh giá', 'grey'),
}
CONCLUSION = {'low': 'low', 'border_low': 'low', 'normal': 'normal', 'border_high': 'high', 'high': 'high', 'na': 'na'}
NOT_MEDICAL = {'SQI', 'AF_flag'}      # chất lượng tín hiệu và cờ rung nhĩ: hiển thị riêng, không phải chỉ số so chuẩn

HRV_NOTE = ('Khoảng dao động giá trị trung bình của các nghiên cứu trên người trưởng thành khỏe mạnh (đo 5 phút). '
            'Giá trị giảm dần theo tuổi, nhưng chưa có chuẩn công suất phổ theo tuổi thống nhất với cách tính của hệ '
            'thống nên vẫn dùng ngưỡng chung; mô hình AI đã hiệu chỉnh theo tuổi khi phân loại.')
HRV_AGE_NOTE = ('Ngưỡng theo nhóm tuổi (bảng “Ngưỡng theo tuổi”) khi hồ sơ có tuổi; cột bên là ngưỡng chung dùng khi chưa có '
                'tuổi (Nunan và cs., 2010).')
NUNAN = 'Nunan và cs., 2010 (tổng quan chuẩn HRV ngắn hạn)'
EWING = 'Ewing và cs., 1985 (tiêu chí nghiệm pháp tim mạch)'
PROJECT = 'Ngưỡng của đề tài'
VOSS_SRC = 'Voss và cs., 2015 (theo tuổi)'

# key, nhóm, nhãn, đơn vị, số lẻ, pha đo, ý nghĩa, mốc ngưỡng, ý nghĩa khi thấp, khi cao, nguồn, ghi chú, nhãn riêng
SPECS = [
    dict(key='HR', group='HRV lúc nghỉ', label='Nhịp tim lúc nghỉ', unit='lần/phút', digits=0, phase='Pha 1 – nghỉ',
         meaning='Số nhịp tim mỗi phút khi ngồi nghỉ, tính từ khoảng nhịp trung bình.',
         norm_lo=60, norm_hi=100,
         low_text='Nhịp tim chậm', high_text='Nhịp tim nhanh',
         source='Hiệp hội Tim mạch Hoa Kỳ (AHA)', note='Người tập luyện thể thao thường xuyên có thể có nhịp 40–60 lần/phút.'),
    dict(key='SDNN', group='HRV lúc nghỉ', label='SDNN', unit='ms', digits=0, phase='Pha 1 – nghỉ',
         meaning='Độ lệch chuẩn khoảng nhịp – biến thiên nhịp tim toàn phần (giao cảm + phó giao cảm).',
         norm_lo=32, norm_hi=93,
         low_text='Biến thiên nhịp tim toàn phần giảm', high_text='Biến thiên cao bất thường – có thể do nhịp không đều hoặc nhiễu',
         source=VOSS_SRC + ' / ' + NUNAN, note=HRV_AGE_NOTE, by_age=True),
    dict(key='RMSSD', group='HRV lúc nghỉ', label='RMSSD', unit='ms', digits=0, phase='Pha 1 – nghỉ',
         meaning='Căn trung bình bình phương hiệu các khoảng nhịp liên tiếp – phản ánh hoạt động phó giao cảm (dây X).',
         norm_lo=19, norm_hi=75,
         low_text='Hoạt động phó giao cảm giảm', high_text='Cao bất thường – có thể do ngoại tâm thu, nhịp không đều hoặc nhiễu',
         source=VOSS_SRC + ' / ' + NUNAN, note=HRV_AGE_NOTE, by_age=True),
    dict(key='pNN50', group='HRV lúc nghỉ', label='pNN50', unit='%', digits=1, phase='Pha 1 – nghỉ',
         meaning='Tỉ lệ cặp nhịp liên tiếp chênh nhau trên 50 ms – liên quan chặt với RMSSD.',
         source='Task Force ESC/NASPE, 1996', note='Chưa có ngưỡng chuẩn thống nhất cho đo 5 phút; chỉ để theo dõi xu hướng.'),
    dict(key='lnLF', group='HRV lúc nghỉ', label='LF – công suất tần số thấp', unit='ms²', digits=0, phase='Pha 1 – nghỉ',
         meaning='Công suất phổ 0,04–0,15 Hz – chịu ảnh hưởng của cả giao cảm và phản xạ áp lực.',
         scale='ln1p', norm_lo=math.log1p(193), norm_hi=math.log1p(1009),
         low_text='Công suất tần số thấp giảm', high_text='Công suất tần số thấp cao',
         source=NUNAN, note=HRV_NOTE),
    dict(key='lnHF', group='HRV lúc nghỉ', label='HF – công suất tần số cao', unit='ms²', digits=0, phase='Pha 1 – nghỉ',
         meaning='Công suất phổ 0,15–0,4 Hz – dao động theo nhịp thở, phản ánh phó giao cảm.',
         scale='ln1p', norm_lo=math.log1p(83), norm_hi=math.log1p(3630),
         low_text='Hoạt động phó giao cảm giảm', high_text='Công suất tần số cao lớn bất thường',
         source=NUNAN, note=HRV_NOTE),
    dict(key='LF_HF', group='HRV lúc nghỉ', label='Tỉ số LF/HF', unit='', digits=2, phase='Pha 1 – nghỉ',
         meaning='Cân bằng tương đối giữa hai dải tần; diễn giải thận trọng vì phụ thuộc nhịp thở.',
         norm_lo=1.1, norm_hi=11.6,
         low_text='Ưu thế tần số cao', high_text='Ưu thế tần số thấp',
         source=NUNAN, note=HRV_NOTE),
    dict(key='SD1', group='HRV lúc nghỉ', label='Poincaré SD1', unit='ms', digits=0, phase='Pha 1 – nghỉ',
         meaning='Độ “xòe” ngắn hạn của đồ thị Poincaré, bằng RMSSD/√2.',
         source='Task Force ESC/NASPE, 1996', note='Không đánh giá riêng – xem RMSSD.'),
    dict(key='SD2', group='HRV lúc nghỉ', label='Poincaré SD2', unit='ms', digits=0, phase='Pha 1 – nghỉ',
         meaning='Độ “xòe” dài hạn của đồ thị Poincaré.',
         source='Task Force ESC/NASPE, 1996', note='Chưa có ngưỡng chuẩn cho đo 5 phút.'),
    dict(key='AF_flag', group='HRV lúc nghỉ', label='Nhịp không đều (nghi rung nhĩ)', unit='', digits=0, phase='Pha 1 – nghỉ',
         meaning='Tỉ lệ khoảng nhịp lệch > 15% trung vị trên 0,18 VÀ entropy Shannon trên 0,87 → nghi rung nhĩ.',
         boolean=True, high_text='Nghi rung nhĩ – cần làm điện tâm đồ',
         source='Dash và cs., 2009; ngưỡng hiệu chỉnh của đề tài',
         note='Không phát hiện không có nghĩa là loại trừ rung nhĩ.'),
    dict(key='EI_diff', group='Nghiệm pháp Ewing', label='E–I khi thở sâu', unit='lần/phút', digits=1, phase='Pha 2 – thở sâu',
         meaning='Trung bình (nhịp tim cao nhất − thấp nhất) của 6 chu kỳ thở 10 s – dự trữ phó giao cảm.',
         norm_lo=15, low_cut=10, detail='Theo Ewing: 11–14 là giới hạn, ≤ 10 là bất thường rõ.',
         low_text='Đáp ứng nhịp tim với thở sâu giảm rõ', border_low_text='Đáp ứng nhịp tim với thở sâu hơi thấp',
         source='Wieling và cs., 1982 (theo tuổi) / ' + EWING, by_age=True,
         note='Giảm tự nhiên theo tuổi: khi có tuổi, dùng ngưỡng dưới của nhóm tuổi (18–44: ≥ 18; 45–64: ≥ 13; ≥ 65: ≥ 11 '
              'lần/phút); cột bên là ngưỡng Ewing dùng khi chưa có tuổi.'),
    dict(key='EI_ratio', group='Nghiệm pháp Ewing', label='Tỉ số E/I', unit='', digits=2, phase='Pha 2 – thở sâu',
         meaning='Khoảng nhịp dài nhất / ngắn nhất trong mỗi chu kỳ thở.',
         source=EWING, note='Ngưỡng phụ thuộc mạnh vào tuổi; chỉ để theo dõi xu hướng.'),
    dict(key='r30_15', group='Nghiệm pháp Ewing', label='Tỉ số 30:15 khi đứng dậy', unit='', digits=2, phase='Pha 3 – đứng dậy',
         meaning='Khoảng nhịp dài nhất (nhịp 25–35) / ngắn nhất (nhịp 10–20) sau khi đứng – phản xạ thụ thể áp lực.',
         norm_lo=1.04, low_cut=1.00, detail='Theo Ewing: 1,01–1,03 là giới hạn, ≤ 1,00 là bất thường rõ.',
         low_text='Đáp ứng nhịp tim khi đứng dậy bất thường', border_low_text='Đáp ứng nhịp tim khi đứng dậy hơi thấp',
         source=EWING, note='Ngưỡng không hiệu chỉnh theo tuổi: chưa có chuẩn theo tuổi đo bằng cách tính nhịp của quy trình này.'),
    dict(key='dHR_stand', group='Nghiệm pháp Ewing', label='Mức tăng nhịp tim khi đứng', unit='lần/phút', digits=0,
         phase='Pha 3 – đứng dậy',
         meaning='Nhịp tim cao nhất trong 25 nhịp đầu sau khi đứng trừ nhịp tim trước khi đứng.',
         high_cut=30,
         high_text='Nhịp tim tăng nhiều khi đứng – gợi ý hội chứng nhịp nhanh tư thế, cần đánh giá thêm',
         source='Tiêu chí hội chứng nhịp nhanh tư thế đứng (POTS): tăng ≥ 30 lần/phút',
         by_age=True,
         note='Tiêu chí POTS đánh giá trong 10 phút đứng; quy trình chỉ đo 1 phút nên đây chỉ là dấu hiệu sàng lọc. '
              'Người 12–19 tuổi: ngưỡng ≥ 40 lần/phút.'),
    dict(key='dT_ms', group='Hình thái sóng PPG', label='ΔT tâm thu – tâm trương', unit='ms', digits=0, phase='Pha 1 – nghỉ',
         meaning='Khoảng cách giữa đỉnh tâm thu và đỉnh/điểm uốn tâm trương; động mạch càng cứng ΔT càng ngắn.',
         norm_lo=180, project=True,
         low_text='Sóng phản xạ đến sớm – gợi ý tăng độ cứng động mạch',
         source=PROJECT + ' (Millasseau và cs., 2002 về nguyên lý)'),
    dict(key='RI', group='Hình thái sóng PPG', label='Chỉ số phản xạ RI', unit='', digits=2, phase='Pha 1 – nghỉ',
         meaning='Biên độ đỉnh tâm trương / đỉnh tâm thu – phản ánh trương lực mạch nhỏ.',
         source='Chowienczyk và cs., 1999', note='Chưa có ngưỡng chuẩn; dùng làm đầu vào cho mô hình AI.'),
    dict(key='b_a', group='Hình thái sóng PPG', label='Tỉ số b/a (SDPPG)', unit='', digits=2, phase='Pha 1 – nghỉ',
         meaning='Tỉ số sóng b/a trên đạo hàm bậc hai của PPG; tăng (ít âm hơn) theo tuổi mạch máu.',
         source='Takazawa và cs., 1998', note='Chưa có ngưỡng chuẩn; dùng làm đầu vào cho mô hình AI.'),
    dict(key='SQI', group='Chất lượng tín hiệu', label='Chỉ số chất lượng tín hiệu (SQI)', unit='', digits=2, phase='Toàn phiên',
         meaning='Tương quan trung bình của từng nhịp với nhịp mẫu. Dưới ngưỡng thì phiên không được phân tích.',
         norm_lo=0.90, low_text='Tín hiệu kém – cần đo lại',
         source='Li & Clifford, 2012; ngưỡng của đề tài'),
    dict(key='sbp', group='Lâm sàng (từ hồ sơ)', label='Huyết áp tâm thu tự đo', unit='mmHg', digits=0, phase='Hồ sơ',
         meaning='Huyết áp tâm thu khai trong hồ sơ người bệnh.',
         norm_lo=90, norm_hi=129, high_cut=140, detail='130–139: bình thường cao; ≥ 140: tăng huyết áp.',
         low_text='Huyết áp thấp', border_high_text='Huyết áp bình thường cao', high_text='Tăng huyết áp',
         source='Phân loại của Hội Tim mạch học Việt Nam / ESC: < 130 bình thường, 130–139 bình thường cao, ≥ 140 tăng huyết áp'),
    dict(key='bmi', group='Lâm sàng (từ hồ sơ)', label='BMI', unit='kg/m²', digits=1, phase='Hồ sơ',
         meaning='Chỉ số khối cơ thể = cân nặng / chiều cao².',
         norm_lo=18.5, norm_hi=22.9, high_cut=25, detail='23–24,9: thừa cân; ≥ 25: béo phì (người châu Á).',
         low_text='Thiếu cân', border_high_text='Thừa cân', high_text='Béo phì',
         source='Phân loại cho người châu Á (WHO 2004; WPRO 2000): 23–24,9 thừa cân, ≥ 25 béo phì'),
]
SPEC_KEYS = [s['key'] for s in SPECS]
CUTS = ('low_cut', 'norm_lo', 'norm_hi', 'high_cut')

# ---------------------------------------------------------------------------------------------------------------
# Ngưỡng theo tuổi. Các chỉ số dưới đây giảm (hoặc thay đổi) rõ theo tuổi nên được so với ngưỡng của nhóm tuổi;
# các chỉ số khác dùng ngưỡng chung của người trưởng thành.
#
# SDNN, RMSSD: Voss và cs., PLoS ONE 2015 – 1.906 người khỏe (KORA S4), đo 5 phút, trung bình ± SD theo thập niên
#   (bảng 5 nữ, bảng 7 nam). Gộp hai giới theo cỡ mẫu, giả định phân phối log-chuẩn → khoảng 5–95 bách phân vị.
#   Khác biệt nam/nữ ≤ 4 ms nên không tách giới. Dưới 25 tuổi dùng nhóm 25–34, trên 74 dùng nhóm 65–74.
# E–I khi thở sâu: Wieling và cs., Diabetologia 1982 – 133 người khỏe 10–65 tuổi: giới hạn dưới bình thường
#   (bách phân vị 10) giảm tuyến tính từ 22 (10 tuổi) xuống 11 lần/phút (65 tuổi). Trên 65 tuổi giữ 11.
# Mức tăng nhịp tim khi đứng: đồng thuận HRS 2015 về POTS – tăng ≥ 30 lần/phút ở người lớn, ≥ 40 ở 12–19 tuổi.
# ---------------------------------------------------------------------------------------------------------------
VOSS = 'Voss và cs., PLoS ONE 2015 (1.906 người khỏe, đo 5 phút)'
WIELING = 'Wieling và cs., Diabetologia 1982 (133 người khỏe 10–65 tuổi)'
POTS = 'Đồng thuận HRS 2015 về hội chứng nhịp nhanh tư thế đứng'
# Ba vùng tuổi (khớp các thập niên của Voss 2015): thanh niên, trung niên, cao tuổi
AGE_GROUPS = [(None, 44, '18–44', 'Thanh niên'), (45, 64, '45–64', 'Trung niên'), (65, None, '≥ 65', 'Cao tuổi')]
SEX_LABEL = {0: 'nữ', 1: 'nam', None: 'chung'}
VOSS_RANGE = {           # (bách phân vị 5, bách phân vị 95) theo nhóm tuổi – tính bởi scripts/age_norms.py
    'SDNN':  {0: [(22, 84), (17, 60), (13, 50)], 1: [(23, 84), (17, 63), (13, 54)], None: [(23, 84), (17, 62), (13, 53)]},
    'RMSSD': {0: [(15, 78), (9, 49), (6, 41)], 1: [(14, 72), (9, 43), (7, 39)], None: [(14, 75), (9, 45), (7, 40)]},
}
EI_GROUP_AGE = [31, 55, 65]          # tuổi đại diện (giữa nhóm) để lấy ngưỡng E–I của Wieling cho từng nhóm
ADULT_AGE = 18


def age_group(age):
    """Tuổi → chỉ số nhóm (0 thanh niên, 1 trung niên, 2 cao tuổi)."""
    for i, (lo, hi, _, _) in enumerate(AGE_GROUPS):
        if (lo is None or age >= lo) and (hi is None or age <= hi):
            return i
    return len(AGE_GROUPS) - 1


def group_label(age):
    i = age_group(age)
    return f'{AGE_GROUPS[i][3].lower()} {AGE_GROUPS[i][2]} tuổi'


def ei_lower(age):
    """Giới hạn dưới bình thường của E–I theo tuổi (Wieling 1982): 22 lần/phút lúc 10 tuổi → 11 lúc 65 tuổi."""
    a = min(max(age, 10), 65)
    return round(22 - 0.2 * (a - 10), 1)


def ei_group_lower(i):
    return round(ei_lower(EI_GROUP_AGE[i]))


def age_cuts(key, age, male=None):
    """Mốc ngưỡng theo nhóm tuổi (và giới) → (dict mốc, nhãn căn cứ, nguồn) hoặc None nếu chỉ số không theo tuổi."""
    i = age_group(age)
    sex = male if male in (0, 1) else None
    if key in VOSS_RANGE:
        lo, hi = VOSS_RANGE[key][sex][i]
        return (dict(low_cut=None, norm_lo=lo, norm_hi=hi, high_cut=None),
                f'nhóm {AGE_GROUPS[i][2]} tuổi' + (f', {SEX_LABEL[sex]}' if sex is not None else ''), VOSS)
    if key == 'EI_diff':
        lo = ei_group_lower(i)
        return dict(low_cut=min(10, lo - 0.5), norm_lo=lo, norm_hi=None, high_cut=None), f'nhóm {AGE_GROUPS[i][2]} tuổi', WIELING
    if key == 'dHR_stand':
        return (dict(low_cut=None, norm_lo=None, norm_hi=None, high_cut=40 if age < 20 else 30),
                '12–19 tuổi' if age < 20 else '≥ 20 tuổi', POTS)
    return None


AGE_KEYS = ('SDNN', 'RMSSD', 'EI_diff', 'dHR_stand')


def personalize(specs, age=None, male=None):
    """
    Bảng ngưỡng áp dụng cho MỘT người: chỉ số phụ thuộc tuổi lấy ngưỡng theo nhóm tuổi (và giới, nếu biết).
    Ngưỡng quản trị viên đã chỉnh được giữ nguyên cho mọi tuổi. Mỗi spec có thêm 'basis' (căn cứ ngưỡng).
    """
    if specs.get('_person'):
        return specs
    out = {k: dict(v) for k, v in specs.items()}
    out['_person'] = dict(age=age, male=male)
    for key in AGE_KEYS:
        sp = out[key]
        if sp.get('overridden'):
            sp['basis'] = 'ngưỡng do quản trị viên đặt'
            continue
        if age is None:
            sp['basis'] = 'ngưỡng chung – chưa có tuổi'
            sp['age_missing'] = True
            continue
        cuts, label, source = age_cuts(key, age, male)
        sp.update(cuts)
        sp.update(basis=f'theo tuổi: {label}', age_source=source, age_based=True, detail='')
    return out


def age_table():
    """Bảng ngưỡng theo 3 nhóm tuổi cho trang giới thiệu."""
    rows = []
    for i, (_, _, label, name) in enumerate(AGE_GROUPS):
        rows.append(dict(label=label, name=name,
                         **{f'{k}_{s}': '{} – {}'.format(*VOSS_RANGE[k][sx][i])
                            for k in ('SDNN', 'RMSSD') for s, sx in (('nu', 0), ('nam', 1), ('chung', None))},
                         EI='≥ ' + str(ei_group_lower(i)), dHR='≥ 40 (12–19 tuổi) / ≥ 30' if i == 0 else '≥ 30'))
    return rows



def defaults():
    return {s['key']: deepcopy(s) for s in SPECS}


def load_overrides(db):
    r = db.one("SELECT value FROM settings WHERE key = 'reference_overrides'")
    try:
        return json.loads(r['value']) if r else {}
    except ValueError:
        return {}


def current(db=None):
    """Bảng ngưỡng đang dùng = mặc định + phần quản trị viên đã chỉnh."""
    specs = defaults()
    if db is not None:
        for key, cuts in load_overrides(db).items():
            if key in specs:
                for c in CUTS:
                    if c in cuts:
                        specs[key][c] = cuts[c]
                specs[key]['overridden'] = True
    return specs


def validate_cuts(cuts, label):
    """Kiểm tra thứ tự low_cut < norm_lo ≤ norm_hi < high_cut. Trả về dict đã làm sạch hoặc ném ValueError."""
    vals = [(c, cuts.get(c)) for c in CUTS]
    present = [(c, v) for c, v in vals if v is not None]
    for (c1, v1), (c2, v2) in zip(present, present[1:]):
        bad = v1 > v2 if (c1, c2) == ('norm_lo', 'norm_hi') else v1 >= v2
        if bad:
            raise ValueError(f'{label}: các mốc phải tăng dần (thấp ≤ … < bình thường … < cao).')
    return {c: v for c, v in vals}


def status_of(value, spec):
    """Giá trị → mã trạng thái: low | border_low | normal | border_high | high | na."""
    if spec.get('boolean'):
        if value is None:
            return 'na'
        return 'high' if value else 'normal'
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 'na'
    lo, hi, lc, hc = (spec.get(c) for c in ('norm_lo', 'norm_hi', 'low_cut', 'high_cut'))
    if lo is None and hi is None and lc is None and hc is None:
        return 'na'
    if lc is not None and value <= lc:
        return 'low'
    if hc is not None and value >= hc:
        return 'high'
    if lo is not None and value < lo:
        return 'border_low' if lc is not None else 'low'
    if hi is not None and value > hi:
        return 'border_high' if hc is not None else 'high'
    return 'normal'


def fmt(v, digits):
    """Định dạng số kiểu Việt Nam: 1.234,5."""
    if v is None:
        return '—'
    return f'{v:,.{digits}f}'.replace(',', '\x00').replace('.', ',').replace('\x00', '.')


def nice(v):
    """Số ngưỡng gọn: 15 → '15', 1.04 → '1,04', 1009 → '1.009'."""
    if v is None:
        return None
    if abs(v - round(v)) < 1e-9:
        return fmt(round(v), 0)
    return f'{v:.3f}'.rstrip('0').replace('.', ',')


def to_display(v, spec):
    """Giá trị lưu trữ → đơn vị hiển thị (LF/HF lưu dạng ln(ms²+1), hiển thị ms²)."""
    if v is None:
        return None
    return math.expm1(v) if spec.get('scale') == 'ln1p' else v


def from_display(v, spec):
    if v is None:
        return None
    return math.log1p(v) if spec.get('scale') == 'ln1p' else v


def _cut(spec, c):
    v = to_display(spec.get(c), spec)
    if v is not None and spec.get('scale') == 'ln1p':
        v = round(v)
    return v


def bands(spec):
    """Ba vùng kết luận: thấp, bình thường, cao (chữ, theo đơn vị hiển thị) + ghi chú chi tiết."""
    f = nice
    if spec.get('boolean'):
        return dict(low='—', normal='Không', high='Có', detail='')
    lo, hi, lc, hc = (_cut(spec, c) for c in ('norm_lo', 'norm_hi', 'low_cut', 'high_cut'))
    if lo is None and hi is None and lc is None and hc is None:
        return dict(low='—', normal='Chưa có ngưỡng chuẩn', high='—', detail='')
    out = dict(low='—', normal='—', high='—', detail='' if spec.get('overridden') else spec.get('detail', ''))
    if lo is not None:
        out['low'] = f'< {f(lo)}'
    elif lc is not None:
        out['low'] = f'≤ {f(lc)}'
    if hi is not None:
        out['high'] = f'> {f(hi)}'
    elif hc is not None:
        out['high'] = f'≥ {f(hc)}'
    if lo is not None and hi is not None:
        out['normal'] = f'{f(lo)} – {f(hi)}'
    elif lo is not None:
        out['normal'] = f'≥ {f(lo)}'
    elif hi is not None:
        out['normal'] = f'≤ {f(hi)}'
    elif hc is not None:
        out['normal'] = f'< {f(hc)}'
    elif lc is not None:
        out['normal'] = f'> {f(lc)}'
    return out


def label_of(status, spec):
    if spec.get('boolean'):
        return 'Có' if status in ('high', 'border_high') else 'Không'
    return STATUS[status][0]


def text_of(status, spec):
    if status in ('low', 'high'):
        return spec.get(status + '_text', '')
    if status in ('border_low', 'border_high'):
        return spec.get(status + '_text') or spec.get(status.replace('border_', '') + '_text', '')
    return ''


def values_from(features, clin=None):
    """Lấy giá trị các chỉ số từ gói đặc trưng + hồ sơ lâm sàng."""
    clin = clin or {}
    v = {k: features.get(k) for k in SPEC_KEYS if k in features}
    if features.get('meanNN'):
        v['HR'] = 60000.0 / features['meanNN']
    v['AF_flag'] = bool(features.get('AF_flag')) if 'AF_flag' in features else None
    v['sbp'] = clin.get('sbp')
    v['bmi'] = clin.get('bmi')
    return v


def evaluate(features, clin=None, specs=None):
    """
    So từng chỉ số với ngưỡng chuẩn → kết luận 3 mức: low (Thấp) | normal (Bình thường) | high (Cao).
    Trả về dict(items=[mọi chỉ số], rows=[chỉ số y khoa có giá trị và có ngưỡng – dùng để hiển thị/thông báo],
                low=[...], normal=[...], high=[...], border=[], counts, n_rated).
    Mỗi item: key, label, unit, value, value_text, standard (ngưỡng bình thường), status (3 mức), status_label, color,
              raw_status (gồm cả "giới hạn"), text (ý nghĩa), project (ngưỡng của đề tài, không phải chuẩn y khoa).
    """
    clin = clin or {}
    age = clin.get('age')
    specs = personalize(specs or current(), age, clin.get('male'))
    vals = values_from(features, clin)
    items = []
    for s in SPECS:
        sp = specs[s['key']]
        val = vals.get(s['key'])
        if isinstance(val, float) and math.isnan(val):
            val = None
        raw = status_of(val, sp)
        st = CONCLUSION[raw]
        if sp.get('boolean'):
            vt = '—' if val is None else ('Có' if val else 'Không')
        else:
            vt = '—' if val is None else fmt(to_display(val, sp), sp['digits'])
        rated = sp.get('boolean', False) or any(sp.get(c) is not None for c in CUTS)
        items.append(dict(key=s['key'], group=s['group'], label=sp['label'], unit=sp['unit'], value=val, value_text=vt,
                          status=st, raw_status=raw, status_label=label_of(raw, sp), color=STATUS[st][1],
                          standard=bands(sp)['normal'], normal_text=bands(sp)['normal'], text=text_of(raw, sp),
                          rated=rated, medical=s['key'] not in NOT_MEDICAL, project=bool(sp.get('project')),
                          age_based=bool(sp.get('age_based')), age_missing=bool(sp.get('age_missing')),
                          basis=sp.get('basis', '')))
    rows = [it for it in items if it['medical'] and it['rated'] and it['status'] != 'na']
    order = {'low': 0, 'high': 0, 'normal': 1}
    rows_sorted = sorted(rows, key=lambda it: order[it['status']])      # chỉ số bất thường lên trước
    pick = lambda st: [it for it in rows if it['status'] == st]
    counts = {k: len(pick(k)) for k in ('low', 'normal', 'high')}
    return dict(items=items, rows=rows_sorted, low=pick('low'), high=pick('high'), normal=pick('normal'), border=[],
                counts=counts, n_rated=len(rows), age=age, age_note=age_note(age, clin.get('male')),
                age_group=(AGE_GROUPS[age_group(age)][3] if age is not None else None))


def age_note(age, male=None):
    """Một câu giải thích căn cứ ngưỡng, hiển thị dưới bảng kết quả và trong thông báo."""
    if age is None:
        return ('Chưa có tuổi – SDNN, RMSSD, E–I và mức tăng nhịp tim khi đứng đang so với ngưỡng chung của người trưởng '
                'thành; bổ sung tuổi để đánh giá theo đúng nhóm tuổi.')
    sex = {0: ', nữ', 1: ', nam'}.get(male, '')
    s = (f'{age} tuổi – nhóm {group_label(age)}{sex}: SDNN, RMSSD (theo nhóm tuổi'
         f'{" và giới" if sex else ""}), E–I và mức tăng nhịp tim khi đứng so với ngưỡng của nhóm; '
         'các chỉ số khác dùng ngưỡng chung của người trưởng thành.')
    if male not in (0, 1):
        s += ' Chưa có giới tính – SDNN, RMSSD dùng khoảng chung hai giới.'

    if age < ADULT_AGE:
        s += ' Dưới 18 tuổi: nhịp tim, huyết áp, BMI có chuẩn riêng cho trẻ em – kết luận chỉ mang tính tham khảo.'
    return s


def short(it):
    """'RMSSD: 12 / 19 – 75 ms → Thấp'."""
    unit = f' {it["unit"]}' if it['unit'] else ''
    return f'{it["label"]}: {it["value_text"]} / {it["standard"]}{unit} → {it["status_label"]}'
