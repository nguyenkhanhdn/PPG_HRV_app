"""
API nhận gói đặc trưng đã tính sẵn (kênh phụ; nguồn chính là Google Sheet – xem app/gsheet.py).

  POST /api/v1/measurements      Header: Authorization: Bearer <mã thiết bị>   Body: gói đặc trưng JSON
  GET  /api/v1/measurements      Danh sách lần đo gần nhất của chủ mã thiết bị
  GET  /api/v1/health

Tên trường giống gói JSON của firmware ESP32-S3:
  {"id":"BN-0001","meanNN":..,"SDNN":..,"RMSSD":..,"pNN50":..,"lnLF":..,"lnHF":..,"LF_HF":..,"SD1":..,"SD2":..,
   "AF_flag":false,"EI_diff":..,"EI_ratio":..,"r30_15":..,"dHR_stand":..,"dT_ms":..,"RI":..,"b_a":..,"SQI":..,"n_beats":..}
"""
from flask import Blueprint, request

from .. import ai_service, notify, reference
from ..db import audit, get_db, now_iso
from ..services import ValidationError, profile_gaps, record_measurement

bp = Blueprint('api', __name__, url_prefix='/api/v1')


def device_user():
    auth = request.headers.get('Authorization', '')
    token = auth[7:].strip() if auth.lower().startswith('bearer ') else request.headers.get('X-Device-Token', '').strip()
    if not token:
        return None
    return get_db().one('SELECT * FROM users WHERE device_token = ? AND is_active = 1', [token])


def public_result(user, mid, status, res):
    out = dict(id=user['code'], measurement_id=mid, status=status)
    if status != 'ok':
        out['error'] = res.get('error')
        return out
    out.update(level=res['level'], auto=res['auto'], p_auto=res['p_auto'], p_cvd=res['p_cvd'], af_flag=res['af_flag'],
               notes=res['notes'], recommendations=res['recommendations'], warnings=res['warnings'])
    return out


@bp.route('/health')
def health():
    return dict(status='ok', models=bool(ai_service.models()))


@bp.route('/measurements', methods=['POST'])
def post_measurement():
    user = device_user()
    if not user:
        return dict(error='Mã thiết bị không hợp lệ'), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return dict(error='Thân yêu cầu phải là JSON'), 400
    if payload.get('id') and str(payload['id']) != user['code']:
        return dict(error='Mã người dùng trong gói không khớp với mã thiết bị'), 403
    db = get_db()
    try:
        mid, status, res = record_measurement(db, user, payload, 'device')
    except ValidationError as e:
        return dict(id=user['code'], error=str(e)), 422
    if mid is None:                          # tín hiệu kém: không lưu, thiết bị cần đo lại
        audit('api_reject', f'{user["code"]}: {res.get("error", "")[:120]}', actor='device')
        return dict(id=user['code'], status='retake', error=res.get('error'), saved=False), 422
    feats, _ = ai_service.clean_features(payload)
    notify.create(db, user, mid, None, feats, res.get('clinical') or ai_service.clinical_from_user(user, int(now_iso()[:4])),
                  status, res, reference.current(db), missing=profile_gaps(user))
    audit('api_measurement', f'#{mid} {user["code"]} {status}', actor='device')
    return public_result(user, mid, status, res), 201


@bp.route('/measurements')
def list_measurements():
    user = device_user()
    if not user:
        return dict(error='Mã thiết bị không hợp lệ'), 401
    limit = min(max(request.args.get('limit', 20, type=int), 1), 200)
    rows = get_db().query('SELECT id, measured_at, status, level, auto_class, p_cvd, af_flag, sqi FROM measurements '
                          'WHERE user_id = ? ORDER BY measured_at DESC, id DESC LIMIT ?', [user['id'], limit])
    return dict(id=user['code'], measurements=rows)
