"""Trang giới thiệu bảng chỉ số tham chiếu (công khai) + quản trị viên chỉnh ngưỡng."""
import json

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import ai_service, reference
from ..db import audit, get_db
from ..gsheet import set_setting

bp = Blueprint('info', __name__)


@bp.route('/chi-so')
def reference_page():
    db = get_db()
    specs = reference.current(db)
    groups = []
    for s in reference.SPECS:
        sp = specs[s['key']]
        if not groups or groups[-1][0] != s['group']:
            groups.append((s['group'], []))
        groups[-1][1].append(dict(spec=sp, bands=reference.bands(sp)))
    return render_template('reference.html', groups=groups, specs=specs, CUTS=reference.CUTS,
                           overrides=reference.load_overrides(db), metrics=ai_service.metrics(),
                           age_rows=reference.age_table(), REF=reference)


def _same(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-6)


def _num(raw):
    raw = (raw or '').strip().replace(',', '.')
    return float(raw) if raw else None


@bp.route('/chi-so/nguong', methods=['POST'])
def edit_thresholds():
    if g.user is None or g.user['role'] != 'admin':
        abort(403, 'Chỉ quản trị viên được chỉnh ngưỡng.')
    db = get_db()
    if request.form.get('action') == 'reset':
        set_setting(db, 'reference_overrides', '{}')
        audit('reference_reset', 'Khôi phục ngưỡng mặc định', actor=g.user['username'])
        flash('Đã khôi phục toàn bộ ngưỡng mặc định.', 'ok')
        return redirect(url_for('info.reference_page') + '#chinh-nguong')
    defaults = reference.defaults()
    overrides, changed = {}, []
    try:
        for s in reference.SPECS:
            if s.get('boolean'):
                continue
            k = s['key']
            cuts = {c: reference.from_display(_num(request.form.get(f'{k}.{c}')), s) for c in reference.CUTS}
            cuts = reference.validate_cuts(cuts, s['label'])
            if any(not _same(cuts[c], defaults[k].get(c)) for c in reference.CUTS):
                overrides[k] = cuts
                changed.append(s['label'])
    except ValueError as e:
        flash(str(e) if 'mốc' in str(e) else 'Ngưỡng phải là số.', 'error')
        return redirect(url_for('info.reference_page') + '#chinh-nguong')
    set_setting(db, 'reference_overrides', json.dumps(overrides))
    audit('reference_edit', ', '.join(changed) or 'không đổi', actor=g.user['username'])
    flash('Đã lưu ngưỡng' + (': ' + ', '.join(changed) + ' khác mặc định.' if changed else ' (giống mặc định).'), 'ok')
    return redirect(url_for('info.reference_page') + '#chinh-nguong')
