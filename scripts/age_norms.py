"""
Tính khoảng tham chiếu SDNN, RMSSD theo 3 NHÓM TUỔI và giới (app/reference.py, VOSS_RANGE) từ Voss và cs.,
PLoS ONE 2015 (doi:10.1371/journal.pone.0118308): bảng 5 (nữ) và bảng 7 (nam), trung bình ± độ lệch chuẩn đo 5 phút
theo thập niên 25–34, 35–44, 45–54, 55–64, 65–74.

Nhóm tuổi:  18–44 (thanh niên)  = thập niên 25–34 + 35–44
            45–64 (trung niên)  = 45–54 + 55–64
            ≥ 65  (cao tuổi)    = 65–74
Gộp các thập niên (và hai giới cho cột "chung") theo cỡ mẫu bằng trộn mô-men, giả định phân phối log-chuẩn
→ bách phân vị 5 và 95.

    python scripts/age_norms.py
"""
import math

FEMALE = dict(N=[208, 259, 158, 95, 62],
              SDNN=[(48.7, 19.0), (45.4, 20.5), (36.9, 13.8), (30.6, 12.4), (27.8, 11.8)],
              RMSSD=[(42.9, 22.8), (35.4, 18.5), (26.3, 13.6), (21.4, 11.9), (19.1, 11.8)])
MALE = dict(N=[330, 292, 235, 183, 84],
            SDNN=[(50.0, 20.9), (44.6, 16.8), (36.8, 14.6), (32.8, 14.7), (29.6, 13.2)],
            RMSSD=[(39.7, 19.9), (32.0, 16.5), (23.0, 10.9), (19.9, 11.1), (19.1, 10.7)])
GROUPS = [('18–44', [0, 1]), ('45–64', [2, 3]), ('≥ 65', [4])]
Z95 = 1.645


def lognormal_p5_p95(mean, sd):
    var = math.log(1 + (sd / mean) ** 2)
    mu, s = math.log(mean) - var / 2, math.sqrt(var)
    return math.exp(mu - Z95 * s), math.exp(mu + Z95 * s)


def mix(parts):
    """parts: [(n, mean, sd)] → (mean, sd) của hỗn hợp."""
    n = sum(p[0] for p in parts)
    m = sum(p[0] * p[1] for p in parts) / n
    second = sum(p[0] * (p[2] ** 2 + p[1] ** 2) for p in parts) / n
    return m, math.sqrt(second - m * m)


def ranges(key):
    out = {}
    for sex, tables in (('nu', [FEMALE]), ('nam', [MALE]), ('chung', [FEMALE, MALE])):
        out[sex] = [tuple(round(v) for v in lognormal_p5_p95(*mix([(t['N'][i], *t[key][i]) for t in tables for i in idx])))
                    for _, idx in GROUPS]
    return out


if __name__ == '__main__':
    for key in ('SDNN', 'RMSSD'):
        print(key, ranges(key))
