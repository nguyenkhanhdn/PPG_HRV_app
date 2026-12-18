"""
Trò chuyện với "Bác sĩ AI" về kết quả đo của một người bệnh.

Hai chế độ trả lời:
  - Claude (Anthropic API) khi máy chủ có biến môi trường ANTHROPIC_API_KEY: mô hình ngôn ngữ trả lời tự do, được cấp
    toàn bộ kết quả đo, ngưỡng chuẩn theo nhóm tuổi và khuyến nghị của hệ thống, cùng các quy tắc an toàn.
  - Trợ lý nội bộ (mặc định, không cần mạng): nhận diện ý định câu hỏi (chỉ số nào, ý nghĩa, nên làm gì, so với lần
    trước, cách đo…) và trả lời từ chính kết quả phân tích.
Cả hai đều: không chẩn đoán, không kê đơn; gặp dấu hiệu cấp cứu (đau ngực, khó thở, ngất…) → khuyên gọi 115 ngay.
"""
import json
import os
import re
import unicodedata
import urllib.error
import urllib.request

from . import ai_service, reference, trends
from .db import now_iso

MAX_HISTORY = 12                  # số lượt hội thoại gần nhất gửi kèm cho mô hình ngôn ngữ
MAX_LEN = 1000                    # độ dài tối đa một câu hỏi
API_URL = 'https://api.anthropic.com/v1/messages'
DISCLAIMER = 'Thông tin chỉ mang tính tầm soát, không thay thế khám và chẩn đoán của bác sĩ.'
EMERGENCY = ('dau nguc', 'tuc nguc', 'kho tho', 'ngat', 'xiu', 'lip moi tim', 'liet', 'meo mieng', 'noi ngong',
             'tim dap rat nhanh', 'vat va', 'ngung tho', 'bat tinh')
SUGGESTIONS = ['Tóm tắt kết quả đo của tôi', 'Chỉ số nào bất thường?', 'RMSSD của tôi có ý nghĩa gì?',
               'Tôi nên làm gì tiếp theo?', 'So với lần đo trước thì sao?', 'Làm sao để đo cho chính xác?']


# ------------------------------------------------------------------ tiện ích
def fold(s):
    """Bỏ dấu tiếng Việt, chữ thường – để so khớp từ khóa."""
    s = unicodedata.normalize('NFD', (s or '').lower()).replace('đ', 'd')
    return re.sub(r'\s+', ' ', ''.join(c for c in s if unicodedata.category(c) != 'Mn')).strip()


def backend():
    return 'claude' if os.environ.get('ANTHROPIC_API_KEY') else 'local'


def backend_label():
    return 'Claude (Anthropic)' if backend() == 'claude' else 'Trợ lý nội bộ (không cần mạng)'


# ------------------------------------------------------------------ ngữ cảnh người bệnh
def context(db, user, measurements):
    """Gom kết quả để trả lời: lần đo hợp lệ mới nhất, bảng so chuẩn theo nhóm tuổi, khuyến nghị, xu hướng."""
    ok = [m for m in measurements if m['status'] == 'ok']
    latest = ok[-1] if ok else None
    ctx = dict(user=user, latest=latest, prev=ok[-2] if len(ok) > 1 else None, n=len(ok))
    if latest:
        clin = latest['result'].get('clinical') or ai_service.clinical_from_user(user, int(latest['measured_at'][:4]))
        ctx['clin'] = clin
        ctx['ev'] = reference.evaluate(latest['features'], clin, reference.current(db))
        ctx['trend'] = trends.analyze(measurements)
    return ctx


def _row(ctx, key):
    for r in (ctx.get('ev') or {}).get('items', []):
        if r['key'] == key:
            return r
    return None


def _who(ctx):
    u, clin = ctx['user'], ctx.get('clin') or {}
    parts = []
    if clin.get('age') is not None:
        parts.append(f"{clin['age']} tuổi (nhóm {reference.group_label(clin['age'])})")
    if clin.get('male') in (0, 1):
        parts.append('nam' if clin['male'] else 'nữ')
    if u.get('height_cm'):
        parts.append(f"cao {u['height_cm']:g} cm")
    return ', '.join(parts) or 'chưa có tuổi, giới tính, chiều cao'


def context_text(ctx):
    """Ngữ cảnh dạng văn bản cho mô hình ngôn ngữ."""
    u = ctx['user']
    lines = [f"Người bệnh: {u.get('full_name') or u['code']} (mã {u['code']}) – {_who(ctx)}."]
    if not ctx.get('latest'):
        lines.append('Chưa có lần đo hợp lệ nào.')
        return '\n'.join(lines)
    m, r, ev = ctx['latest'], ctx['latest']['result'], ctx['ev']
    lines.append(f"Lần đo hợp lệ mới nhất: {m['measured_at'][:16].replace('T', ' ')} UTC; tổng {ctx['n']} lần đo hợp lệ.")
    lines.append(f"Mức khuyến nghị của AI: {r.get('level')}; nguy cơ tim mạch (mô hình B): "
                 f"{round(100 * r['p_cvd']) if r.get('p_cvd') is not None else '?'}%; chức năng thần kinh tự chủ (mô hình A): "
                 f"{['Bình thường', 'Rối loạn sớm', 'Rối loạn rõ'][r['auto_class']] if r.get('auto_class') is not None else '?'}.")
    lines.append('Bảng so chuẩn (giá trị / ngưỡng / kết luận / căn cứ):')
    for it in ev['rows']:
        lines.append(f"- {it['label']}: {it['value_text']} {it['unit']} / {it['standard']} → {it['status_label']}"
                     + (f" ({it['basis']})" if it.get('basis') else '') + (f" – {it['text']}" if it.get('text') else ''))
    lines.append('Ghi chú ngưỡng: ' + ev['age_note'])
    for n in r.get('notes', []):
        lines.append('Nhận định: ' + (n['text'] if isinstance(n, dict) else str(n)))
    for rec in r.get('recommendations', []):
        lines.append('Khuyến nghị: ' + str(rec))
    for w in r.get('warnings', []):
        lines.append('Lưu ý độ tin cậy: ' + str(w))
    tr = ctx.get('trend') or {}
    for it in tr.get('items', [])[:6]:
        if it.get('delta') is not None:
            lines.append(f"Xu hướng {it['label']}: lần cuối {it['last']:.{it['digits']}f} {it['unit']}, "
                         f"thay đổi so với lần trước {it['delta']:+.{it['digits']}f}.")
    return '\n'.join(lines)


SYSTEM = """Bạn là "Bác sĩ AI" – trợ lý tầm soát sức khỏe tim mạch và thần kinh tự chủ của hệ thống đo PPG/HRV,
trò chuyện bằng tiếng Việt với người bệnh hoặc nhân viên y tế về KẾT QUẢ ĐO bên dưới.
Quy tắc:
- Chỉ dựa trên dữ liệu được cung cấp và kiến thức y khoa phổ thông; nếu thiếu dữ liệu thì nói rõ, không bịa số liệu.
- Giải thích dễ hiểu, ngắn gọn (tối đa khoảng 200 từ), dùng đúng giá trị đo và ngưỡng theo nhóm tuổi đã cho.
- Không chẩn đoán bệnh, không kê đơn, không đổi liều thuốc; khuyến khích đi khám khi mức khuyến nghị là CẦN KHÁM.
- Nếu người dùng mô tả dấu hiệu cấp cứu (đau ngực, khó thở, ngất, yếu liệt…) → khuyên gọi 115 hoặc đến cơ sở y tế gần
  nhất NGAY, trước mọi nội dung khác.
- Bạn là trí tuệ nhân tạo, không phải bác sĩ thật; nhắc điều này khi người dùng hỏi về điều trị.
DỮ LIỆU NGƯỜI BỆNH:
"""


# ------------------------------------------------------------------ trả lời bằng Claude
def ask_claude(ctx, history, question):
    key = os.environ['ANTHROPIC_API_KEY']
    msgs = [dict(role='assistant' if h['role'] == 'assistant' else 'user', content=h['content'])
            for h in history[-MAX_HISTORY:]]
    while msgs and msgs[0]['role'] != 'user':
        msgs.pop(0)
    merged = []
    for m in msgs + [dict(role='user', content=question)]:
        if merged and merged[-1]['role'] == m['role']:
            merged[-1]['content'] += '\n' + m['content']
        else:
            merged.append(dict(m))
    body = json.dumps(dict(model=os.environ.get('AI_CHAT_MODEL', 'claude-sonnet-5-5'), max_tokens=700,
                           system=SYSTEM + context_text(ctx), messages=merged)).encode()
    req = urllib.request.Request(API_URL, data=body, method='POST', headers={
        'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    with urllib.request.urlopen(req, timeout=40) as r:
        data = json.loads(r.read().decode())
    return ''.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text').strip()


# ------------------------------------------------------------------ trợ lý nội bộ
TOPICS = [  # (khóa chỉ số, từ khóa đã bỏ dấu, giải thích)
    ('HR', ('nhip tim', 'mach', 'tim dap', 'heart rate', ' hr'),
     'Nhịp tim lúc nghỉ cho biết tim đập bao nhiêu lần mỗi phút khi ngồi yên. Nhịp nhanh có thể do lo lắng, sốt, thiếu '
     'nước, cà phê, thiếu máu, cường giáp; nhịp chậm thường gặp ở người tập thể thao hoặc do thuốc.'),
    ('SDNN', ('sdnn',), 'SDNN là độ biến thiên nhịp tim toàn phần – tim khỏe thì khoảng cách giữa các nhịp thay đổi '
     'linh hoạt. SDNN thấp gợi ý hệ thần kinh tự chủ điều hòa nhịp tim kém linh hoạt.'),
    ('RMSSD', ('rmssd', 'pho giao cam', 'day x', 'bien thien nhip', 'hrv'),
     'RMSSD phản ánh hoạt động của hệ phó giao cảm (dây thần kinh X) – phần “thư giãn, phục hồi” của cơ thể. RMSSD '
     'thấp gặp khi căng thẳng, thiếu ngủ, mệt mỏi, đái tháo đường lâu năm hoặc tuổi cao.'),
    ('lnLF', (' lf', 'tan so thap'), 'LF là công suất dao động nhịp tim tần số thấp (0,04–0,15 Hz), chịu ảnh hưởng của cả '
     'giao cảm và phản xạ áp lực.'),
    ('lnHF', (' hf', 'tan so cao'), 'HF là công suất dao động nhịp tim theo nhịp thở (0,15–0,4 Hz), phản ánh phó giao cảm.'),
    ('LF_HF', ('lf/hf', 'lf hf', 'can bang'), 'Tỉ số LF/HF mô tả cân bằng tương đối giữa hai dải tần; cần diễn giải '
     'thận trọng vì phụ thuộc cách thở.'),
    ('EI_diff', ('e-i', 'e–i', 'e i ', 'tho sau', 'hit vao'), 'E–I là chênh lệch nhịp tim giữa hít vào và thở ra khi thở '
     'sâu 6 lần/phút – đo “dự trữ” phó giao cảm. E–I giảm theo tuổi nên được so với ngưỡng của nhóm tuổi.'),
    ('r30_15', ('30:15', '30 15', 'dung day', 'dung len'), 'Tỉ số 30:15 đo phản xạ của tim khi bạn đứng dậy: nhịp tim '
     'tăng rồi chậm lại quanh nhịp thứ 30. Tỉ số thấp gợi ý phản xạ áp lực kém.'),
    ('dHR_stand', ('tang nhip', 'chong mat khi dung', 'pots'), 'Mức tăng nhịp tim khi đứng: tăng ≥ 30 lần/phút (≥ 40 ở '
     '12–19 tuổi) gợi ý hội chứng nhịp nhanh tư thế đứng; quy trình chỉ đo 1 phút nên đây là dấu hiệu sàng lọc.'),
    ('dT_ms', ('delta t', 'dt', 'cung dong mach', 'xo cung', 'dong mach'), 'ΔT là thời gian từ đỉnh tâm thu tới sóng phản xạ '
     '– động mạch càng cứng thì sóng phản xạ về càng sớm (ΔT ngắn). Đây là ngưỡng của đề tài, chưa phải chuẩn y khoa.'),
    ('sbp', ('huyet ap',), 'Huyết áp tâm thu lấy từ hồ sơ (đo bằng máy đo huyết áp), không đo từ PPG.'),
    ('bmi', ('bmi', 'can nang', 'beo', 'gay'), 'BMI = cân nặng / chiều cao²; ngưỡng cho người châu Á 18,5–22,9.'),
]


def _status_sentence(r):
    if r is None or r['status'] == 'na':
        return 'Lần đo này chưa tính được chỉ số này.'
    s = f"Giá trị của bạn: **{r['value_text']} {r['unit']}**, ngưỡng chuẩn {r['standard']} {r['unit']}".rstrip()
    if r.get('basis'):
        s += f" ({r['basis']})"
    s += f" → **{r['status_label']}**."
    if r.get('text') and r['status'] != 'normal':
        s += ' ' + r['text'] + '.'
    return s


def _summary(ctx):
    r, ev = ctx['latest']['result'], ctx['ev']
    c = ev['counts']
    lines = [f"Lần đo mới nhất ({ctx['latest']['measured_at'][:10]}): mức khuyến nghị **{r.get('level')}**. "
             f"So với chuẩn y khoa: {c['low']} chỉ số thấp, {c['normal']} bình thường, {c['high']} cao "
             f"({_who(ctx)})."]
    bad = ev['low'] + ev['high']
    if bad:
        lines.append('Chỉ số cần chú ý: ' + '; '.join(f"{b['label']} {b['value_text']} {b['unit']} ({b['status_label'].lower()})"
                                                       for b in bad) + '.')
    if r.get('p_cvd') is not None:
        lines.append(f"Mô hình AI ước tính xác suất thuộc nhóm nguy cơ tim mạch cao: {round(100 * r['p_cvd'])}%.")
    return ' '.join(lines)


def _recs(ctx):
    recs = ctx['latest']['result'].get('recommendations') or []
    return 'Khuyến nghị cho bạn:\n' + '\n'.join(f'- {x}' for x in recs) if recs else 'Hiện chưa có khuyến nghị riêng.'


def _compare(ctx):
    if not ctx.get('prev'):
        return 'Bạn mới có 1 lần đo hợp lệ – cần ít nhất 2 lần để so sánh; nên đo lại sau 2–4 tuần, cùng giờ và điều kiện.'
    a, b = ctx['prev']['features'], ctx['latest']['features']
    out = []
    for k, lab, unit, nd in (('RMSSD', 'RMSSD', 'ms', 0), ('SDNN', 'SDNN', 'ms', 0), ('EI_diff', 'E–I', 'lần/phút', 1),
                             ('r30_15', 'Tỉ số 30:15', '', 2)):
        if a.get(k) is not None and b.get(k) is not None:
            d = b[k] - a[k]
            out.append(f"{lab}: {a[k]:.{nd}f} → {b[k]:.{nd}f} {unit} ({'tăng' if d > 0 else 'giảm' if d < 0 else 'không đổi'}"
                       f" {abs(d):.{nd}f})".replace('.', ','))
    if a.get('meanNN') and b.get('meanNN'):
        out.append(f"Nhịp tim: {60000 / a['meanNN']:.0f} → {60000 / b['meanNN']:.0f} lần/phút")
    lv = (ctx['prev']['result'].get('level'), ctx['latest']['result'].get('level'))
    return (f"So với lần trước ({ctx['prev']['measured_at'][:10]}): mức khuyến nghị {lv[0]} → {lv[1]}.\n"
            + '\n'.join('- ' + x for x in out) + '\nMột lần thay đổi đơn lẻ chưa đủ kết luận – hãy theo dõi xu hướng qua nhiều lần đo.')


HOW_TO = ('Để đo chính xác: ngồi nghỉ 5 phút trước khi đo; không cà phê, thuốc lá, vận động mạnh trong 1–2 giờ trước; '
          'giữ ấm tay; đặt ngón tay vào **kẹp ngón** cho chắc, không bóp mạnh, không cử động và không nói chuyện khi đo; '
          'làm theo hướng dẫn trên màn hình: 5 phút nghỉ → 1 phút thở sâu 6 lần/phút → 1 phút đứng dậy. '
          'Đo vào cùng giờ trong ngày ở các lần sau để so sánh được.')


def ask_local(ctx, question):
    q = ' ' + fold(question) + ' '
    if any(k in q for k in EMERGENCY):
        return ('⚠️ Các dấu hiệu bạn mô tả có thể là cấp cứu. Hãy **gọi 115** hoặc đến cơ sở y tế gần nhất **ngay**, '
                'không chờ kết quả đo. Nếu có người bên cạnh, nhờ họ hỗ trợ.')
    if any(k in q for k in ('cach do', 'do lai', 'do the nao', 'chinh xac', 'kep', 'huong dan do', 'chuan bi')):
        return HOW_TO
    if not ctx.get('latest'):
        return ('Bạn chưa có lần đo hợp lệ nào (các phiên tín hiệu kém đã bị loại khỏi dữ liệu). ' + HOW_TO)
    if any(k in q for k in ('rung nhi', 'nhip khong deu', 'loan nhip')):
        af = ctx['latest']['features'].get('AF_flag')
        return ('Lần đo này **có dấu hiệu nhịp không đều – nghi rung nhĩ**. Cần làm điện tâm đồ để xác định; hãy đi khám sớm.'
                if af else 'Lần đo này không phát hiện nhịp không đều. Lưu ý: điều này không loại trừ hoàn toàn rung nhĩ.')
    for key, words, expl in TOPICS:
        if any(w in q for w in words):
            r = _row(ctx, key)
            return expl + '\n\n' + _status_sentence(r)
    if any(k in q for k in ('so sanh', 'lan truoc', 'lan do truoc', 'so voi', 'xu huong', 'thay doi', 'tien trien')):
        return _compare(ctx)
    if any(k in q for k in ('nen lam gi', 'khuyen nghi', 'loi khuyen', 'an uong', 'tap', 'dieu tri', 'thuoc', 'cai thien')):
        txt = _recs(ctx)
        if any(k in q for k in ('thuoc', 'dieu tri')):
            txt += '\n\nTôi là trợ lý AI, không kê đơn hay thay đổi thuốc – việc này cần bác sĩ khám trực tiếp.'
        return txt
    if any(k in q for k in ('tuoi', 'nhom tuoi', 'gioi', 'chieu cao', 'nguong')):
        return ctx['ev']['age_note'] + f" Thông tin hiện có: {_who(ctx)}."
    if any(k in q for k in ('bat thuong', 'chi so nao', 'thap', 'cao', 'van de')):
        bad = ctx['ev']['low'] + ctx['ev']['high']
        if not bad:
            return 'Tất cả các chỉ số đã đánh giá đều trong ngưỡng bình thường của nhóm tuổi.'
        return 'Các chỉ số ngoài ngưỡng chuẩn:\n' + '\n'.join(f"- {b['label']}: " + _status_sentence(b) for b in bad)
    if any(k in q for k in ('nguy hiem', 'co sao', 'benh gi', 'co bi', 'nguy co', 'muc khuyen nghi', 'can kham')):
        r = ctx['latest']['result']
        why = '; '.join((n['text'] if isinstance(n, dict) else str(n)) for n in r.get('notes', [])[:3])
        return (f"Mức khuyến nghị **{r.get('level')}**." + (f" Lý do chính: {why}." if why else '')
                + ' Đây là kết quả tầm soát, không phải chẩn đoán; '
                + ('bạn nên đi khám để bác sĩ đánh giá đầy đủ.' if r.get('level') == 'CẦN KHÁM' else 'hãy tiếp tục theo dõi định kỳ.'))
    if any(k in q for k in ('tom tat', 'ket qua', 'the nao', 'tong quan', 'xin chao', 'chao')):
        return _summary(ctx)
    return ('Tôi có thể giải thích kết quả đo của bạn. Bạn thử hỏi: '
            + '; '.join(f'“{s}”' for s in SUGGESTIONS[:5]) + '.')


# ------------------------------------------------------------------ hội thoại
def history(db, user_id, limit=60):
    rows = db.query('SELECT * FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?', [user_id, limit])
    return list(reversed(rows))


def reply(db, user, measurements, question, author):
    """Lưu câu hỏi, sinh câu trả lời, lưu câu trả lời. Trả về (bản ghi câu trả lời, chế độ đã dùng)."""
    question = (question or '').strip()[:MAX_LEN]
    if not question:
        raise ValueError('Câu hỏi trống')
    hist = history(db, user['id'], MAX_HISTORY)
    db.insert('chat_messages', dict(user_id=user['id'], role='user', content=question, author=author, created_at=now_iso()))
    ctx = context(db, user, measurements)
    mode = backend()
    answer = None
    if mode == 'claude':
        try:
            answer = ask_claude(ctx, hist, question)
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError):
            answer, mode = None, 'local'
    if not answer:
        answer, mode = ask_local(ctx, question), 'local'
    rid = db.insert('chat_messages', dict(user_id=user['id'], role='assistant', content=answer, author=mode,
                                          created_at=now_iso()))
    db.commit()
    return db.one('SELECT * FROM chat_messages WHERE id = ?', [rid]), mode
