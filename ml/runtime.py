"""Check the training environment before deserializing a trusted local model."""
from pathlib import Path
import hashlib
import json
import warnings
import joblib
import sklearn
from sklearn.exceptions import InconsistentVersionWarning

class ModelUnavailable(RuntimeError):
    pass

def stamp(path):
    path = Path(path)
    stamp = {'sklearn': sklearn.__version__, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    path.with_suffix('.version.json').write_text(json.dumps(stamp), encoding='utf-8')

def load(path):
    path = Path(path)
    try:
        meta = json.loads(path.with_suffix('.version.json').read_text(encoding='utf-8'))
        if meta['sklearn'] != sklearn.__version__:
            raise ModelUnavailable(f"Mô hình cần scikit-learn {meta['sklearn']}, đang dùng {sklearn.__version__}. "
                                   "Dừng máy chủ rồi chạy KHOI_DONG.bat trong thư mục dự án.")
        if meta['sha256'] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ModelUnavailable("Tệp AI khác bản đã ghi nhận. Khôi phục bộ tệp mô hình cùng phiên bản.")
        with warnings.catch_warnings():
            warnings.simplefilter('error', InconsistentVersionWarning)
            model = joblib.load(path)
        for key in ('A','A_lite','B','colsA','colsB','colsA_lite','B_coef','ref'):
            if key not in model:
                raise ValueError(key)
        return model
    except ModelUnavailable:
        raise
    except Exception as exc:
        raise ModelUnavailable('Không đọc được mô hình. Kiểm tra ml/models.joblib và ml/models.version.json rồi chạy KHOI_DONG.bat.') from exc

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    model = load(root/'models.joblib')
    import pandas as pd
    import numpy as np
    x = pd.read_csv(root/'cohort_features.csv', nrows=3)
    for name, cols in [('A','colsA'),('A_lite','colsA_lite'),('B','colsB')]:
        p = model[name].predict_proba(x[model[cols]])
        assert np.isfinite(p).all() and np.allclose(p.sum(axis=1),1)
    print('OK - scikit-learn', sklearn.__version__, '- A, A_lite, B')
