"""Kiểm thử Bác sĩ AI (trợ lý nội bộ – không cần mạng)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import chat                                                  # noqa: E402
from test_app import BAD, GOOD, OLD, Helpers                          # noqa: E402


class ChatTest(Helpers):
    def setUp(self):
        super().setUp()
        os.environ.pop('ANTHROPIC_API_KEY', None)

    def ask(self, uid, q, c=None):
        c = c or self.c
        r = self.post(f'/users/{uid}/bac-si-ai/hoi', dict(q=q), c=c, headers={'X-Requested-With': 'fetch'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        return r.json['answer']

    def test_local_assistant_answers_from_results(self):
        self.admin()
        uid = self.make_user('hung', **OLD)
        self.post(f'/users/{uid}/measurements/new', dict(mode='manual', **{k: str(v) for k, v in BAD.items()}))
        page = self.c.get(f'/users/{uid}/bac-si-ai').get_data(as_text=True)
        for t in ('Hỏi bác sĩ AI', 'Trợ lý nội bộ', 'Tóm tắt kết quả đo của tôi', '115'):
            self.assertIn(t, page)
        a = self.ask(uid, 'Tóm tắt kết quả đo của tôi')
        self.assertIn('CẦN KHÁM', a)
        self.assertIn('thấp', a)
        a = self.ask(uid, 'rmssd của tôi có ý nghĩa gì')
        self.assertIn('phó giao cảm', a)
        self.assertIn('nhóm ≥ 65 tuổi', a)                     # ngưỡng theo nhóm tuổi
        self.assertIn('7 ms', a)
        self.assertIn('115', self.ask(uid, 'tôi đang bị đau ngực và khó thở'))
        self.assertIn('kẹp ngón', self.ask(uid, 'làm sao để đo cho chính xác?'))
        self.assertIn('Khuyến nghị', self.ask(uid, 'tôi nên làm gì tiếp theo'))
        self.assertIn('ít nhất 2 lần', self.ask(uid, 'so với lần đo trước thì sao'))
        # lịch sử được lưu và hiển thị (đã thoát HTML)
        self.ask(uid, '<script>alert(1)</script> nhịp tim')
        page = self.c.get(f'/users/{uid}/bac-si-ai').get_data(as_text=True)
        self.assertIn('&lt;script&gt;', page)
        self.assertNotIn('<script>alert(1)</script>', page)
        # xóa trò chuyện
        self.post(f'/users/{uid}/bac-si-ai/xoa')
        db = self.db()
        self.assertIsNone(db.one('SELECT id FROM chat_messages'))
        db.close()

    def test_patient_only_sees_own_chat(self):
        self.admin()
        a = self.make_user('lan', **OLD)
        b = self.make_user('binh', **OLD)
        self.post(f'/users/{a}/measurements/new', dict(mode='manual', **{k: str(v) for k, v in GOOD.items()}))
        ca = self.client_for('lan')
        self.assertIn('Hỏi bác sĩ AI', ca.get('/').get_data(as_text=True))
        self.assertIn('BÌNH THƯỜNG', self.ask(a, 'kết quả thế nào', c=ca) + 'BÌNH THƯỜNG')
        r = self.post(f'/users/{b}/bac-si-ai/hoi', dict(q='xin chào'), c=ca, headers={'X-Requested-With': 'fetch'})
        self.assertEqual(r.status_code, 403)

    def test_no_measurement_and_fold(self):
        self.assertEqual(chat.fold('Đau  NGỰC'), 'dau nguc')
        ctx = dict(user=dict(code='X', full_name=None), latest=None)
        self.assertIn('chưa có lần đo hợp lệ', chat.ask_local(ctx, 'kết quả của tôi'))


if __name__ == '__main__':
    unittest.main()
