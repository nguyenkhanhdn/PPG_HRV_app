"""
Sinh quần thể tạo sẵn song song (nhiều tiến trình) → ml/cohort_features.csv.
    python -m ml.build_cohort_parallel [số người] [tỉ lệ phiên có lỗi thiết bị]
"""
import os
import sys
import warnings
from multiprocessing import Pool

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def _chunk(args):
    warnings.filterwarnings('ignore')
    from ml import ppg_sim
    n, seed, share = args
    return ppg_sim.build_cohort(n=n, seed=seed, glitch_share=share)


def build(n=3000, share=0.25, workers=None, chunk=100, seed=2026):
    jobs = [(min(chunk, n - i), seed * 1000 + k, share) for k, i in enumerate(range(0, n, chunk))]
    with Pool(workers or os.cpu_count()) as pool:
        parts = pool.map(_chunk, jobs)
    return pd.concat(parts, ignore_index=True)


if __name__ == '__main__':
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    share = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25
    df = build(n, share)
    df.to_csv(os.path.join(HERE, 'cohort_features.csv'), index=False)
    print(len(df), 'phiên;', int((df.glitch_in > 0).sum()), 'phiên có lỗi thiết bị')
