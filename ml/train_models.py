"""
Huấn luyện và đánh giá hai mô hình AI (theo mục 3.3.3 của báo cáo):
  - Mô hình A: phân loại chức năng thần kinh tự chủ 3 mức  – chọn giữa Rừng ngẫu nhiên và Gradient Boosting (19 đặc trưng)
  - Mô hình B: xác suất nguy cơ biến chứng tim mạch cao     – Hồi quy logistic, 23 đặc trưng (giải thích được)
Dữ liệu: quần thể tạo sẵn (ml/build_cohort_parallel.py), có một phần phiên mang lỗi kiểu thiết bị đã qua bộ sửa lỗi.
Phiên không đạt chất lượng (cùng quy tắc với máy chủ: SQI < 0,90; lỗi thiết bị > 8% hoặc > 30% nhịp bị loại) bị LOẠI.
Đánh giá bằng kiểm định chéo phân tầng 5 phần, báo cáo riêng theo 3 nhóm tuổi; đối chiếu với bộ dữ liệu mẫu (xlsx).

Chạy:  python -m ml.train_models            (từ thư mục gốc dự án)
Kết quả: ml/models.joblib, ml/metrics.json
"""
import json
import os
import sys
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from ml import ppg_sim  # noqa: E402

CLIN = ['age', 'male', 'bmi', 'sbp', 'dm', 'htn']
HRV = ['meanNN', 'SDNN', 'RMSSD', 'pNN50', 'lnLF', 'lnHF', 'LF_HF', 'SD1', 'SD2']
EWING = ['EI_diff', 'EI_ratio', 'r30_15', 'dHR_stand']
MORPH = ['dT_ms', 'RI', 'b_a', 'SI_est']
COLS_A = CLIN + HRV + EWING            # 19 đặc trưng
COLS_B = COLS_A + MORPH                # 23 đặc trưng
CVD_HIGH = 0.25                        # ngưỡng điểm nguy cơ tạo sẵn → nhãn "nguy cơ cao"


def ewing_fixed(ei, r3015):
    """Tiêu chí Ewing ngưỡng cố định: 0 bình thường, 1 giới hạn, 2 bất thường (lấy mức xấu hơn)."""
    a = 0 if ei >= 15 else (1 if ei > 10 else 2)
    b = 0 if r3015 >= 1.04 else (1 if r3015 > 1.00 else 2)
    return max(a, b)


def make_A(kind='rf'):
    if kind == 'hgb':
        return Pipeline([('imp', SimpleImputer(strategy='median')),
                         ('gb', HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                               l2_regularization=1.0, class_weight='balanced',
                                                               random_state=0))])
    return Pipeline([('imp', SimpleImputer(strategy='median')),
                     ('rf', RandomForestClassifier(n_estimators=400, min_samples_leaf=2,
                                                   class_weight='balanced_subsample',
                                                   random_state=0, n_jobs=-1))])


AGE_GROUPS = [('18–44', 0, 45), ('45–64', 45, 65), ('≥ 65', 65, 200)]


def usable(df):
    """Cùng quy tắc chất lượng với máy chủ (app/ai_service.quality_issue): phiên không đạt bị loại khỏi dữ liệu."""
    gp = df.get('glitch_pct', pd.Series(0, index=df.index)).fillna(0)
    rej = df.rejected_pct.fillna(100)
    bad = (df.SQI < 0.9) | (gp > 8) | ((gp > 0) & (rej > 30)) | df.RMSSD.isna()
    return ~bad


def make_B():
    return Pipeline([('imp', SimpleImputer(strategy='median')),
                     ('sc', StandardScaler()),
                     ('lr', LogisticRegression(C=1.0, max_iter=2000))])


def binary_stats(y, yhat):
    tn, fp, fn, tp = confusion_matrix(y, yhat, labels=[0, 1]).ravel()
    return dict(sens=tp / (tp + fn), spec=tn / (tn + fp))


def sample_sessions(xlsx):
    """Đọc bộ dữ liệu mẫu → đặc trưng tính bằng CHÍNH chuỗi xử lý của hệ thống."""
    beats = pd.read_excel(xlsx, 'Beats')
    feats = pd.read_excel(xlsx, 'Features')[['session_id', 'participant_id', 'age_years', 'visit', 'SQI', 'latent_class_SIM']]
    rows = []
    for sid, g in beats.groupby('session_id', sort=False):
        g = g[g.keep_ge_0_8 == 1]
        t = g.t_ms.to_numpy() / 1000.0
        tp = np.concatenate([[t[0] - g.interval_ms.iloc[0] / 1000.0], t])
        f = ppg_sim.features_from_peaks(tp)
        f['session_id'] = sid
        f['SQI_beats'] = float(g.SQI.mean())
        rows.append(f)
    return feats.merge(pd.DataFrame(rows), on='session_id').rename(columns={'age_years': 'age'})


def main():
    t0 = time.time()
    csv = os.path.join(HERE, 'cohort_features.csv')
    if not os.path.exists(csv):
        print('Sinh quần thể tạo sẵn 3000 người ...')
        from ml.build_cohort_parallel import build
        build(3000, 0.25).to_csv(csv, index=False)
    df_all = pd.read_csv(csv)
    df = df_all[usable(df_all)].reset_index(drop=True)
    yA = df.auto_cls.to_numpy()
    yB = (df.cvd_score >= CVD_HIGH).astype(int).to_numpy()
    cv = StratifiedKFold(5, shuffle=True, random_state=0)
    M = {'n_total': int(len(df_all)), 'n_used': int(len(df)), 'n_retake': int(len(df_all) - len(df)),
         'class_counts_A': np.bincount(yA, minlength=3).tolist(), 'prevalence_B': float(yB.mean())}

    if 'glitch_in' in df_all:
        g_all = df_all[df_all.glitch_in > 0]
        M['device_glitch'] = dict(n_sessions=int(len(g_all)), n_rescued=int(usable(g_all).sum()),
                                  rmssd_abs_err_median=float((df.RMSSD - df.RMSSD_true)[df.glitch_in > 0].abs().median()),
                                  rmssd_abs_err_median_clean=float((df.RMSSD - df.RMSSD_true)[df.glitch_in == 0].abs().median()))

    # bộ kiểm tra độc lập: quần thể sinh riêng (hạt giống khác), KHÔNG dùng để huấn luyện
    hold_csv = os.path.join(HERE, 'cohort_holdout.csv')
    hold = None
    if os.path.exists(hold_csv):
        hold = pd.read_csv(hold_csv)
        hold = hold[usable(hold)].reset_index(drop=True)

    # ---------------- Mô hình A: chọn thuật toán theo F1 (trung bình kiểm định chéo và bộ kiểm tra độc lập)
    cand = {}
    for kind in ('rf', 'hgb'):
        p_ = cross_val_predict(make_A(kind), df[COLS_A], yA, cv=cv, method='predict_proba')
        f_cv = f1_score(yA, p_.argmax(1), average='macro')
        f_ho = None
        if hold is not None:
            f_ho = f1_score(hold.auto_cls, make_A(kind).fit(df[COLS_A], yA).predict(hold[COLS_A]), average='macro')
        cand[kind] = (f_cv if f_ho is None else (f_cv + f_ho) / 2, p_, f_cv, f_ho)
    kindA = max(cand, key=lambda k: cand[k][0])
    M['A_candidates'] = {k: dict(f1_macro=v[2], f1_holdout=v[3]) for k, v in cand.items()}
    M['A_algorithm'] = {'rf': 'Rừng ngẫu nhiên 400 cây', 'hgb': 'Gradient Boosting (HistGB) 300 vòng'}[kindA]
    pA = cand[kindA][1]
    hat = pA.argmax(1)
    M['A'] = dict(accuracy=accuracy_score(yA, hat), f1_macro=f1_score(yA, hat, average='macro'),
                  auc_any=roc_auc_score(yA > 0, 1 - pA[:, 0]),
                  confusion=confusion_matrix(yA, hat).tolist(), **binary_stats(yA > 0, hat > 0))
    ew = np.array([ewing_fixed(a, b) for a, b in zip(df.EI_diff, df.r30_15)])
    M['ewing_fixed'] = dict(accuracy=accuracy_score(yA, ew), f1_macro=f1_score(yA, ew, average='macro'),
                            confusion=confusion_matrix(yA, ew).tolist(), **binary_stats(yA > 0, ew > 0))

    # ---------------- Mô hình B
    pB = cross_val_predict(make_B(), df[COLS_B], yB, cv=cv, method='predict_proba')[:, 1]
    M['B'] = dict(auc=roc_auc_score(yB, pB), **binary_stats(yB, pB >= 0.5))

    # ---------------- Theo 3 nhóm tuổi
    M['by_age'] = {}
    for name, lo, hi in AGE_GROUPS:
        m = ((df.age >= lo) & (df.age < hi)).to_numpy()
        if m.sum() < 20:
            continue
        M['by_age'][name] = dict(n=int(m.sum()), A_accuracy=accuracy_score(yA[m], hat[m]),
                                 A_f1_macro=f1_score(yA[m], hat[m], average='macro'),
                                 B_auc=roc_auc_score(yB[m], pB[m]) if 0 < yB[m].mean() < 1 else None,
                                 **{'A_' + k: v for k, v in binary_stats(yA[m] > 0, hat[m] > 0).items()})
    pBc = cross_val_predict(make_B(), df[CLIN], yB, cv=cv, method='predict_proba')[:, 1]
    M['B_clinical_only'] = dict(auc=roc_auc_score(yB, pBc), **binary_stats(yB, pBc >= 0.5))

    # ---------------- Huấn luyện bản cuối trên toàn bộ dữ liệu
    A = make_A(kindA).fit(df[COLS_A], yA)
    B = make_B().fit(df[COLS_B], yB)
    if hold is not None:
        hA = A.predict(hold[COLS_A])
        yBh = (hold.cvd_score >= CVD_HIGH).astype(int)
        M['holdout'] = dict(n=int(len(hold)), A_accuracy=accuracy_score(hold.auto_cls, hA),
                            A_f1_macro=f1_score(hold.auto_cls, hA, average='macro'),
                            B_auc=roc_auc_score(yBh, B.predict_proba(hold[COLS_B])[:, 1]),
                            **{'A_' + k: v for k, v in binary_stats(hold.auto_cls > 0, hA > 0).items()})
    # Mô hình A rút gọn (tuổi + HRV + nghiệm pháp) dùng khi hồ sơ lâm sàng chưa đầy đủ
    COLS_A_LITE = ['age'] + HRV + EWING
    pAl = cross_val_predict(make_A(kindA), df[COLS_A_LITE], yA, cv=cv, method='predict_proba')
    M['A_lite'] = dict(accuracy=accuracy_score(yA, pAl.argmax(1)), f1_macro=f1_score(yA, pAl.argmax(1), average='macro'),
                       **binary_stats(yA > 0, pAl.argmax(1) > 0))
    A_lite = make_A(kindA).fit(df[COLS_A_LITE], yA)

    # bảng tham chiếu theo nhóm tuổi (người "bình thường" trong tạo sẵn) để giải thích
    ref = {}
    normal = df[df.auto_cls == 0]
    for lo in range(20, 80, 10):
        g = normal[(normal.age >= lo) & (normal.age < lo + 10)]
        ref[str(lo)] = {c: [float(g[c].quantile(q)) for q in (0.05, 0.5, 0.95)] for c in HRV + EWING + MORPH}

    # ---------------- Đối chiếu với bộ dữ liệu mẫu
    xlsx = os.path.join(os.path.dirname(HERE), 'data', 'Du_lieu_mau_nghiem_phap.xlsx')
    if os.path.exists(xlsx):
        s = sample_sessions(xlsx)
        ok = s[s.SQI >= 0.9]
        for c in COLS_A_LITE:
            if c not in ok:
                ok[c] = np.nan
        hat_s = A_lite.predict(ok[COLS_A_LITE])
        ys = ok.latent_class_SIM.to_numpy()
        M['sample_xlsx'] = dict(n_sessions=int(len(s)), n_low_sqi=int((s.SQI < 0.9).sum()), n_eval=int(len(ok)),
                                accuracy=accuracy_score(ys, hat_s), f1_macro=f1_score(ys, hat_s, average='macro'),
                                confusion=confusion_matrix(ys, hat_s, labels=[0, 1, 2]).tolist(),
                                **binary_stats(ys > 0, hat_s > 0),
                                feature_means={c: float(ok[c].mean()) for c in ['RMSSD', 'SDNN', 'EI_diff', 'r30_15']},
                                cohort_means={c: float(df[c].mean()) for c in ['RMSSD', 'SDNN', 'EI_diff', 'r30_15']})

    lr, sc = B.named_steps['lr'], B.named_steps['sc']
    joblib.dump(dict(A=A, A_lite=A_lite, B=B, colsA=COLS_A, colsA_lite=COLS_A_LITE, colsB=COLS_B,
                     clip={c: [float(df[c].quantile(0.005)), float(df[c].quantile(0.995))] for c in COLS_B if c not in ('male', 'dm', 'htn')},
                     ref=ref, medians={c: float(df[c].median()) for c in COLS_B},
                     B_coef=dict(zip(COLS_B, lr.coef_[0].tolist())), B_intercept=float(lr.intercept_[0]),
                     B_mean=dict(zip(COLS_B, sc.mean_.tolist())), B_scale=dict(zip(COLS_B, sc.scale_.tolist())),
                     trained_at=time.time(), algorithm_A=M['A_algorithm'],
                     data_origin=f'SYNTHETIC (ppg_sim, {len(df_all)} phiên, {int((df_all.get("glitch_in", 0) > 0).sum())} có lỗi thiết bị)'),
                os.path.join(HERE, 'models.joblib'), compress=3)
    from ml.runtime import stamp
    stamp(os.path.join(HERE, 'models.joblib'))
    M['train_seconds'] = round(time.time() - t0, 1)
    json.dump(M, open(os.path.join(HERE, 'metrics.json'), 'w'), indent=1, default=float)
    print(json.dumps(M, indent=1, default=float))


if __name__ == '__main__':
    main()
