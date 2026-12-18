**Bản Đo mới** — Xem DO_MOI.md để cập nhật và đo nhiều lần cho một người bệnh.

**Bản cập nhật đồng bộ ngày 14/12/2026** — Đọc CAP_NHAT.md trước khi chạy.

> Windows – đọc HUONG_DAN.md và chạy KHOI_DONG.bat.

# Hệ thống tầm soát nguy cơ tim mạch & rối loạn thần kinh tự chủ qua PPG/HRV

Phần mềm máy chủ (tầng ② AI và tầng ③ người dùng trong sơ đồ kiến trúc của đề tài): **tự động đọc Google Sheet mỗi 15 giây**,
lấy sóng PPG thô **10 Hz (4.200 mẫu/phiên 7 phút)** của từng phiên đo, phân tích theo quy trình 3 pha, chạy hai mô hình AI, đánh giá từng chỉ số
so với **ngưỡng chuẩn y khoa** (kết luận Thấp / Bình thường / Cao), lưu vào **danh mục người bệnh** và hiện **thông báo**
ngay trên trang đầu.

> Kết quả mang tính **tầm soát**, không thay thế chẩn đoán của bác sĩ. Mô hình hiện được huấn luyện trên
> **dữ liệu tạo sẵn** (bộ tạo sẵn ở Phụ lục 4 của báo cáo), chưa được kiểm chứng lâm sàng.

## Chạy nhanh

```bash
pip install -r requirements.txt
python -m unittest discover -s tests      # 56 kiểm thử tự động
python scripts/seed_demo.py               # (tùy chọn) nạp dữ liệu minh họa – toàn bộ là tạo sẵn
python run.py                             # http://127.0.0.1:5000 – tự đồng bộ Google Sheet mỗi 15 giây
```

| Tài khoản | Mật khẩu | Vai trò |
|---|---|---|
| `admin` | `Admin@12345` (bắt buộc đổi khi đăng nhập lần đầu; đặt trước bằng biến `ADMIN_PASSWORD`) | Quản trị |
| `yte01` | `Demo@12345` | Nhân viên y tế (sau khi seed) |
| `demo_an`, `demo_binh`, `demo_chi` | `Demo@12345` | Người bệnh minh họa, mỗi người 6 lần đo hằng tháng |

**Quên mật khẩu / bị khóa tài khoản quản trị:** chạy trên máy chủ (cùng `DATABASE_URL` với ứng dụng)
`python scripts/reset_admin.py` – in ra mật khẩu tạm ngẫu nhiên; hoặc `--password '<mật khẩu tạm>'`, `--username <tên>`.
Tài khoản được mở khóa, trả quyền Quản trị và phải đổi mật khẩu ở lần đăng nhập kế tiếp; dữ liệu khác không đổi.

Mô hình đóng gói dùng scikit-learn 1.9.1. Xem HUONG_DAN.md.

## Cấu hình (biến môi trường)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DATABASE_URL` | `sqlite:///instance/tamsoat.db` | Dùng PostgreSQL: `postgresql://user:pass@host:5432/tamsoat` + `pip install psycopg2-binary` |
| `SECRET_KEY` | tự sinh, lưu ở `instance/secret_key` | Khóa ký phiên đăng nhập |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | `admin`, `Admin@12345` | Tài khoản quản trị tạo ở lần chạy đầu |
| `APP_TIMEZONE` | `Asia/Ho_Chi_Minh` | Múi giờ hiển thị (CSDL lưu UTC) |
| `ANTHROPIC_API_KEY`, `AI_CHAT_MODEL` | (trống), `claude-sonnet-5-5` | Bật Claude cho Bác sĩ AI; trống = trợ lý nội bộ |
| `AUTO_SYNC_SECONDS` | `15` | Chu kỳ đồng bộ Google Sheet chạy nền; `0` = tắt. Quản trị viên cũng bật/tắt và đổi chu kỳ trên giao diện |
| `COOKIE_SECURE` | `0` | Đặt `1` khi chạy sau HTTPS |
| `HOST`, `PORT` | `127.0.0.1`, `5000` | Địa chỉ lắng nghe của `run.py` |

Triển khai thật: `gunicorn -w 2 -b 0.0.0.0:5000 wsgi:app` sau một reverse proxy có HTTPS.

## Cấu trúc

```
ml/ppg_sim.py          Bộ tạo sẵn quần thể ảo + chuỗi xử lý tín hiệu (lọc, dò đỉnh, SQI, HRV, Ewing, hình thái, rung nhĩ)
ml/session.py          Chuẩn bị + phân tích một phiên PPG thô theo 3 pha
ml/train_models.py     Huấn luyện + kiểm định chéo 5 phần + bộ kiểm tra độc lập → models.joblib, metrics.json
ml/build_cohort_parallel.py  Sinh quần thể tạo sẵn song song (có phiên lỗi thiết bị) → cohort_features.csv
app/reference.py       Bảng ngưỡng chỉ số + kết luận Thấp / Bình thường / Cao
app/gsheet.py          Đọc Google Sheet (gviz / CSV), trạng thái phiên, khóa đồng bộ, tạo người bệnh, nhập phiên
app/scheduler.py       Luồng đồng bộ nền
app/notify.py          Tạo và đọc thông báo kết quả
app/ai_service.py      Mô hình A, B → mức khuyến nghị, giải thích, yếu tố ảnh hưởng, khuyến nghị; tiêu chí chất lượng phiên
app/chat.py            Bác sĩ AI: ngữ cảnh kết quả đo, trợ lý nội bộ, Claude (tùy chọn)
app/trends.py          Xu hướng và dự báo 90 ngày từ các lần đo
app/ingest.py          Đọc tệp .json / bảng nhịp / sóng PPG 100 Hz (kênh phụ)
app/services.py        Tạo người dùng / người bệnh, lưu và phân tích lần đo
app/db.py              Lớp CSDL (SQLite / PostgreSQL) + tự nâng cấp CSDL cũ
app/views/             auth, main, staff (trang đầu), patients (danh mục), notifications, info (bảng chỉ số), admin, api
scripts/seed_demo.py         Nạp 60 người giả lập × 2 lần đo từ tệp mẫu + 3 người bệnh minh họa
scripts/sync_gsheet.py       Đồng bộ Google Sheet từ dòng lệnh (một lượt hoặc lặp)
scripts/make_sheet_demo.py   Tạo CSV tạo sẵn đúng định dạng sheet để thử
scripts/simulate_device.py   Gửi một gói đặc trưng tạo sẵn qua HTTP API
scripts/reset_admin.py       Đặt lại / tạo lại tài khoản quản trị
scripts/renumber_patients.py Đánh số lại Người bệnh 1, 2, 3…; --xoa-du-lieu-mau để xóa dữ liệu mẫu
scripts/age_norms.py         Tính khoảng SDNN/RMSSD theo nhóm tuổi từ bảng của Voss 2015
tests/                       Kiểm thử tự động (test_app, test_sync, test_age, test_chat, test_quality)
```

## Nguồn dữ liệu: Google Sheet (tự động mỗi 15 giây)

Tab dữ liệu (`PPG_10Hz`) có các cột:

| Cột | Ý nghĩa |
|---|---|
| `session_id` | mã phiên đo, ví dụ `P009-2`. Mặc định **mỗi session_id là một người bệnh** (xem “Danh mục người bệnh”) |
| `t_ms` | thời gian từ đầu phiên, mỗi mẫu **100 ms (10 Hz) → 4.200 dòng/phiên**; tần số được tự nhận nên dữ liệu 100 Hz cũ vẫn đọc được |
| `phase` | `rest` → `deep_breathing` → `standing`; mốc chuyển pha lấy từ cột này |
| `amplitude_AU` | biên độ PPG thô (đơn vị tùy ý) |
| `measured_at` *(tùy chọn)* | thời điểm đo; nếu thiếu, hệ thống lấy lúc phiên xuất hiện lần đầu trên sheet |

Chia sẻ sheet ở chế độ *Bất kỳ ai có đường liên kết: Người xem*; đường dẫn (có `gid=…`) đặt ở trang **Google Sheet**.

**Một lượt đồng bộ** (luồng nền trong máy chủ web; `app/gsheet.py`, `app/scheduler.py`):

1. Giành **khóa đồng bộ** trong CSDL – nhiều worker, script dòng lệnh hay nút “Đồng bộ ngay” cùng lúc cũng chỉ một lượt chạy.
2. Tải CSV toàn tab để phát hiện đồng hồ chạy lại, nhận diện sóng tạo sẵn và kiểm tra nội dung thay đổi.
3. Theo dõi **trạng thái từng phiên** (bảng `sheet_sessions`, xem ở trang Google Sheet):

   | Trạng thái | Khi nào |
   |---|---|
   | Đang đo | chưa đủ 3 pha; hiển thị pha hiện tại, ví dụ “Pha nghỉ: 200/300 s” |
   | Đã nhập | đã phân tích, tạo người bệnh (nếu mới), lần đo và thông báo |
| Chưa đạt kiểm tra | Giữ hồ sơ, không tạo lần đo hoặc thông báo |
   | Dừng giữa chừng | chưa đủ 3 pha và dữ liệu không đổi 10 phút; ghi tiếp thì tự quay lại hàng chờ |
   | Lỗi | xử lý thất bại; thử lại khi dữ liệu trên sheet thay đổi |
   | Bỏ qua (đã xóa) | lần đo hoặc người bệnh đã bị xóa → **không nhập lại** |
   | Mã không hợp lệ | `session_id` chứa dấu cách hoặc ký tự lạ |

   Phiên được phân tích khi **pha đứng đủ 60 s**, hoặc khi đủ tối thiểu (nghỉ 120 s, thở sâu 45 s, đứng 40 s) **và** dữ liệu
   không đổi trong 45 s. Tối đa 10 phiên mỗi lượt; phần còn lại chờ lượt sau.
4. Với mỗi phiên sẵn sàng: lấy dữ liệu đã tách của phiên đo → **tạo người bệnh nếu mã chưa có** → phân tích 3 pha + AI →
   lưu lần đo → **tạo thông báo**.

Lỗi kết nối Google: chu kỳ tự giãn gấp đôi (tối đa 5 phút) rồi trở lại 15 s khi thành công; lỗi hiện ở trang đầu.
Trang Google Sheet có nút **Phân tích lại** cho từng phiên. Thử khi chưa có dữ liệu thật:
`python scripts/make_sheet_demo.py --code P001 --sessions 2` tạo CSV tạo sẵn 10 Hz đúng định dạng để nhập vào sheet.

### Xử lý tín hiệu 10 Hz

Ở 10 Hz hai mẫu cách nhau 100 ms, trong khi biến thiên nhịp tim chỉ vài chục ms. Dò đỉnh trực tiếp (kể cả nội suy) cho
RMSSD lệch trung bình 27 ms, tương quan với giá trị thật chỉ 0,45, nên không dùng được. Chuỗi xử lý 10 Hz
(`ml/ppg_sim.process_lowrate`) gồm các bước:

1. Ước lượng chu kỳ tim bằng tự tương quan (trung vị nhiều cửa sổ 20 s), dò đỉnh thô với khoảng cách tối thiểu 0,5 chu kỳ để không đếm sóng tâm trương.
2. Dựng **nhịp mẫu độ phân giải 5 ms** bằng “lấy mẫu thời gian tương đương”: các nhịp rơi vào lưới 100 ms ở pha khác nhau,
   gộp mẫu của hàng trăm nhịp sẽ phủ kín dạng sóng. Khi nhịp tim khóa pha với lưới mẫu (ví dụ 75 lần/phút), nội suy PCHIP.
3. **Khớp từng nhịp** với nhịp mẫu theo độ lệch thời gian (cửa sổ co theo khoảng nhịp khi nhịp nhanh lúc đứng) → thời điểm
   đỉnh và hệ số tương quan từng nhịp (SQI); lặp 3 lần.
4. **Hiệu chỉnh sai lệch theo pha lấy mẫu** (chuỗi Fourier 3 bậc, ước lượng từ chính phiên đo).
5. Loại nhịp không khớp (r < 0,95), nhịp biên độ bất thường (cử động), nhịp có mẫu bị rớt sát đỉnh (±150 ms).

Kết quả trên quần thể tạo sẵn, so với nhịp tim thật:

| | RMSSD lệch | Tương quan | Ghi chú |
|---|---|---|---|
| 10 Hz, thiết bị lấy trung bình mỗi 100 ms | 1,8 ms (±3,5) | 0,999 | trường hợp mặc định khi tạo sẵn |
| 10 Hz, lấy 1 mẫu mỗi 100 ms, không lọc | 3,1 ms (±8,6) | 0,973 | vẫn đạt tiêu chí ≤ 5 ms, r ≥ 0,95 |
| 10 Hz, rớt 3% mẫu | 2,1 ms (tối đa 7) | — | bỏ 8,6% số nhịp |
| 100 Hz (bản trước) | 2,4 ms | 0,998 | |

Mô hình AI được huấn luyện lại trên đặc trưng tính từ 10 Hz (70% kiểu lấy trung bình, 30% kiểu lấy 1 mẫu).

### Chuỗi xử lý 3 pha trên máy chủ (`ml/session.py`, `ml/ppg_sim.py`)

| Bước | Nội dung |
|---|---|
| Chuẩn bị | Đưa về lưới đều 100 Hz; mẫu thiếu hoặc bằng 0 được nội suy, khoảng trống ≥ 50 ms đánh dấu hỏng; tự nhận chiều sóng và đảo dấu nếu ngược |
| Pha 1 – nghỉ 5 phút | Lọc thông dải 0,5–8 Hz, dò đỉnh + nội suy parabol, so khớp nhịp mẫu để **loại nhịp nhiễu** → HRV (9 chỉ số), kiểm tra nhịp không đều, hình thái sóng (ΔT, RI, b/a) |
| Pha 2 – thở sâu 1 phút | 6 chu kỳ 10 s tính từ mốc bắt đầu pha → E–I (lần/phút), E/I; cần ≥ 3 chu kỳ hợp lệ |
| Pha 3 – đứng dậy 1 phút | Đánh số nhịp từ mốc đứng (không đánh số lại khi loại nhịp) → tỉ số 30:15, mức tăng nhịp tim so với 30 s trước khi đứng |
| Kiểm soát chất lượng | Sửa lỗi thiết bị (bão hòa, giá trị bị làm tròn, gai) → SQI phiên < 0,90 hoặc mất tín hiệu > 20% → phiên bị loại khỏi dữ liệu; chỉ số không tính được để trống |

Phần hiển thị nhịp tim/thời gian còn lại, thanh hướng dẫn thở trên OLED và còi báo đứng dậy là việc của thiết bị; máy chủ
chỉ cần thiết bị ghi đúng cột `phase` tại các thời điểm đó.

Kênh phụ (không bắt buộc): tải tệp .csv/.xlsx/.json hoặc nhập tay ở trang *Thêm lần đo*; `POST /api/v1/measurements`
nhận gói đặc trưng đã tính sẵn (mã thiết bị xem ở trang *Hồ sơ*).

## Danh mục người bệnh

- Mỗi session_id hợp lệ tạo một hồ sơ riêng với tên Người bệnh 01, Người bệnh 02… Mã giữ đầy đủ hậu tố và chuẩn hóa in hoa.
- **Dữ liệu mẫu không chiếm số** (`seed_demo.py` đặt tên “Người mẫu SIM-001”…, hiện ở mục “Dữ liệu mẫu”).
- **Đánh số lại**: nút “Đánh số lại” ở trang Người bệnh hoặc `python scripts/renumber_patients.py`
  (`--xoa-du-lieu-mau` để xóa dữ liệu mẫu). Tên còn mặc định đổi theo số mới; tên đã sửa tay giữ nguyên.
- Người bệnh tự tạo **chưa có hồ sơ lâm sàng** (AI dùng mô hình rút gọn và ghi cảnh báo; thông báo nhắc bổ sung) và **chưa có
  mật khẩu đăng nhập** – quản trị viên cấp ở trang Tài khoản nếu cần.
- Mã trùng tài khoản nhân viên/quản trị → phiên báo lỗi, không gán nhầm.

## Kết quả so với chuẩn y khoa

Mỗi lần đo, từng chỉ số hiển thị dạng **giá trị đo / ngưỡng chuẩn** và một trong **ba kết luận**:

| Kết luận | Màu | Khi nào |
|---|---|---|
| **Thấp** | cam | dưới khoảng bình thường |
| **Bình thường** | xanh | trong khoảng bình thường |
| **Cao** | cam | trên khoảng bình thường |

Ví dụ: `RMSSD   13 / 19 – 75 ms   Thấp` · `Nhịp tim lúc nghỉ   79 / 60 – 100 lần/phút   Bình thường`.
Chỉ số bất thường xếp lên trước. Mức “giới hạn” của tài liệu gốc (E–I 11–14, 30:15 1,01–1,03, huyết áp 130–139, BMI 23–24,9)
được gộp vào Thấp/Cao và ghi chú trong bảng tham chiếu; AI vẫn dùng mốc “bất thường rõ” để nhấn mạnh mức độ trong phần giải thích.
SQI (chất lượng tín hiệu) và cờ nghi rung nhĩ hiển thị riêng, không nằm trong bảng so chuẩn; chỉ số chưa có ngưỡng chuẩn
(pNN50, SD1, SD2, E/I, RI, b/a) nằm ở mục “Chỉ số khác”.

### Bảng chỉ số tham chiếu (`/chi-so`, công khai)

Giới thiệu 3 pha đo và ngưỡng Thấp – Bình thường – Cao kèm nguồn. `app/reference.py` là nguồn ngưỡng duy nhất cho trang này,
cho bảng kết quả, thông báo và phần giải thích của AI.

Ngưỡng chung (dùng khi chưa có tuổi, hoặc cho chỉ số không phụ thuộc tuổi):

| Chỉ số | Bình thường | Nguồn |
|---|---|---|
| Nhịp tim lúc nghỉ | 60 – 100 lần/phút | AHA |
| SDNN / RMSSD (5 phút) | 32 – 93 ms / 19 – 75 ms | Nunan và cs., 2010 |
| LF / HF / LF/HF | 193 – 1.009 ms² / 83 – 3.630 ms² / 1,1 – 11,6 | Nunan và cs., 2010 |
| E–I khi thở sâu | ≥ 15 lần/phút | Ewing và cs., 1985 |
| Tỉ số 30:15 | ≥ 1,04 | Ewing và cs., 1985 |
| Mức tăng nhịp tim khi đứng | < 30 lần/phút | Tiêu chí POTS (chỉ là dấu hiệu sàng lọc vì chỉ đo 1 phút) |
| ΔT sóng mạch* | ≥ 180 ms | *Ngưỡng của đề tài, chưa phải chuẩn y khoa (đánh dấu * trên giao diện) |
| Huyết áp tâm thu (hồ sơ) | 90 – 129 mmHg | Hội Tim mạch học Việt Nam / ESC |
| BMI (hồ sơ) | 18,5 – 22,9 kg/m² | Phân loại cho người châu Á (WHO 2004, WPRO 2000) |

Quản trị viên chỉnh được ngưỡng ngay trên trang (nhập theo đơn vị hiển thị, LF/HF bằng ms²; có kiểm tra thứ tự các mốc,
ghi nhật ký, nút khôi phục mặc định). Ngưỡng đã chỉnh của một chỉ số áp dụng cho mọi tuổi (thay ngưỡng theo tuổi).

### Đánh giá theo 3 nhóm tuổi, giới tính, chiều cao

Khi người bệnh có **tuổi**, bốn chỉ số thay đổi rõ theo tuổi được so với ngưỡng của **nhóm tuổi**: thanh niên 18–44,
trung niên 45–64, cao tuổi ≥ 65 (tuổi tại lần đo = năm đo − năm sinh). SDNN, RMSSD còn tách theo **giới tính** khi biết giới.
Các chỉ số khác giữ ngưỡng chung. Chưa có tuổi → ngưỡng chung, kết quả ghi “ngưỡng chung · chưa có tuổi”.

| Nhóm tuổi | SDNN nữ / nam / chưa rõ (ms) | RMSSD nữ / nam / chưa rõ (ms) | E–I (lần/phút) | Tăng nhịp khi đứng – Cao |
|---|---|---|---|---|
| Thanh niên 18–44 | 22–84 / 23–84 / 23–84 | 15–78 / 14–72 / 14–75 | ≥ 18 | ≥ 30 (12–19 tuổi: ≥ 40) |
| Trung niên 45–64 | 17–60 / 17–63 / 17–62 | 9–49 / 9–43 / 9–45 | ≥ 13 | ≥ 30 |
| Cao tuổi ≥ 65 | 13–50 / 13–54 / 13–53 | 6–41 / 7–39 / 7–40 | ≥ 11 | ≥ 30 |

- **SDNN, RMSSD**: Voss và cs., PLoS ONE 2015 – 1.906 người khỏe (KORA S4), đo 5 phút, trung bình ± SD theo thập niên và giới.
  Hệ thống gộp các thập niên trong nhóm (25–34 + 35–44, 45–54 + 55–64, 65–74) theo cỡ mẫu và ước tính bách phân vị 5–95
  với giả định log-chuẩn (`scripts/age_norms.py`).
- **E–I**: Wieling và cs., Diabetologia 1982 – giới hạn dưới (bách phân vị 10) = 22 − 0,2 × (tuổi − 10), lấy tại tuổi giữa
  nhóm (31, 55, 65).
- **Mức tăng nhịp tim khi đứng**: đồng thuận HRS 2015 về POTS.
- **Không hiệu chỉnh tuổi**: nhịp tim, LF, HF, LF/HF, 30:15, ΔT, huyết áp, BMI.
- **Chiều cao**: dùng tính BMI (cùng cân nặng) và chỉ số cứng động mạch ước lượng SI = chiều cao / ΔT – đầu vào mô hình B.

**Nhập nhanh** ngay trong danh mục người bệnh: mỗi dòng có ô *Tuổi*, *Giới* (Nam/Nữ), *Chiều cao (cm)* và nút *Lưu*; bộ lọc
“Chưa có tuổi/giới/chiều cao”. Cũng nhập được ở trang hồ sơ (ô *Tuổi* hoặc *năm sinh*). Khi lưu, hệ thống **phân tích lại
mọi lần đo và dựng lại thông báo** theo ngưỡng mới. Thông báo hiển thị “68 tuổi · Cao tuổi · nam”; mỗi dòng chỉ số theo tuổi
ghi căn cứ, ví dụ `RMSSD 11 / 7 – 39 ms · theo tuổi: nhóm ≥ 65 tuổi, nam`.

## Thông báo trên trang đầu – mới nhất ở trên cùng

- Mỗi phiên nhập từ sheet (và từ API) tạo một thông báo gồm bảng **Chỉ số – Giá trị đo / Ngưỡng chuẩn – Kết luận**, tổng số
  thấp / bình thường / cao, mức khuyến nghị của AI, cờ nghi rung nhĩ, “Người bệnh mới”, hồ sơ còn thiếu.
- **Thứ tự**: thông báo, danh sách theo dõi và danh mục người bệnh đều xếp **người/kết quả mới nhất ở trên cùng**; thông báo mới
  đến trong lúc đang mở trang được chèn lên đầu danh sách (trang tự hỏi máy chủ mỗi 15 giây, không cần tải lại).
- Nhân viên y tế đánh dấu “Đã xem” từng thông báo hoặc tất cả; trang **Thông báo** xem lịch sử, lọc theo mức.
- **Người bệnh**: trang đầu có bảng kết quả so chuẩn của lần đo mới nhất và tự báo khi có kết quả mới.
- Thông báo tạo từ phiên bản trước được tự dựng lại theo dạng mới khi hiển thị.

## Mô hình AI

Huấn luyện lại (06/12/2026) trên **3.000 phiên tạo sẵn** (`python -m ml.build_cohort_parallel 3000 0.25`), tuổi rải đều
20–80 (đủ 3 nhóm tuổi), 25% phiên mang **lỗi kiểu thiết bị** (gai đơn mẫu 1–10%, bão hòa, giá trị bị làm tròn) đã qua bộ sửa lỗi.
Phiên không đạt chất lượng bị **loại khỏi dữ liệu huấn luyện** theo đúng quy tắc của máy chủ (437 phiên). Đánh giá thêm trên
**bộ kiểm tra độc lập** 1.193 phiên sinh riêng (`ml/cohort_holdout.csv`, không dùng để huấn luyện).

| | Mô hình A – thần kinh tự chủ | Mô hình B – nguy cơ tim mạch |
|---|---|---|
| Thuật toán | Rừng ngẫu nhiên 400 cây (chọn tự động giữa RF và Gradient Boosting theo F1) | Hồi quy logistic (giải thích được) |
| Đầu vào | 19 đặc trưng: lâm sàng (tuổi, giới, BMI, huyết áp, ĐTĐ, THA) + HRV nghỉ (9) + nghiệm pháp (4) | 23 đặc trưng: thêm ΔT, RI, b/a, SI = chiều cao/ΔT |
| Kiểm định chéo 5 phần (2.563 phiên) | Độ chính xác 92,0%; F1 0,836; độ nhạy 89,8%; độ đặc hiệu 97,2% | AUC 0,968 (chỉ lâm sàng 0,961) |
| Bộ kiểm tra độc lập (1.193 phiên) | Độ chính xác 94,7%; F1 0,894; độ nhạy 91,3%; độ đặc hiệu 97,6% | AUC 0,965 |
| So sánh | Ewing ngưỡng cố định: độ đặc hiệu 56,4% | |

Theo nhóm tuổi (kiểm định chéo): thanh niên – độ chính xác 97,0%, AUC B 0,965; trung niên – 90,9%, AUC 0,902; cao tuổi –
85,3%, độ nhạy 93,4%, AUC 0,916. Trang *Mô hình AI* hiển thị đầy đủ. Kiểm định chéo nay gồm cả phiên đã sửa lỗi thiết bị nên
khó hơn lần trước (F1 0,891 trên dữ liệu sạch); trên bộ kiểm tra độc lập (sạch) kết quả tương đương lần trước.

Luật mức khuyến nghị: **CẦN KHÁM** nếu nguy cơ ≥ 50% hoặc rối loạn rõ hoặc nghi rung nhĩ; **THEO DÕI** nếu nguy cơ 30–50%
hoặc rối loạn sớm; còn lại **BÌNH THƯỜNG**.

Cơ chế an toàn: hồ sơ thiếu → mô hình A rút gọn + cảnh báo; giá trị ngoài phạm vi huấn luyện được đưa về biên kèm cảnh báo;
cập nhật hồ sơ → tự phân tích lại các lần đo cũ. Dự báo xu hướng: hồi quy tuyến tính theo thời gian (cần ≥ 3 lần đo đạt chất
lượng, trải ≥ 14 ngày), ngoại suy 90 ngày.

## Loại phiên tín hiệu kém khỏi dữ liệu

Phiên không đạt chất lượng **không còn được lưu** thành lần đo “cần đo lại”:

- Google Sheet giữ hồ sơ, không tạo kết quả AI cho phiên chưa đạt.
- Nhập tay / tải tệp: báo lỗi “Không lưu – …”, không ghi vào CSDL. API thiết bị: trả 422 `{"status": "retake", "saved": false}`.
- Khi khởi động, hệ thống giữ hồ sơ cũ và số thứ tự đã cấp.
- Tiêu chí: SQI < 0,90; mất tín hiệu > 20%; hoặc ở phiên phải sửa lỗi thiết bị: > 8% mẫu lỗi, > 30% nhịp không dùng được,
  hay chuỗi khoảng nhịp còn sai lệch thô.

### AI sửa lỗi thiết bị trước khi tính chỉ số

1. Mẫu bão hòa (65535) và giá trị bị làm tròn bội số 8192 (khi xuất hiện dày bất thường) → coi như mất mẫu.
2. Gai đơn mẫu: ở 10 Hz đỉnh tâm thu thật cũng chỉ rộng 1 mẫu nên không lọc theo độ rộng được. AI dựng **mô hình nhịp**
   (nhịp mẫu bền bằng trung vị trên sóng đã chặn biên), lặp: mẫu lệch khỏi mô hình hơn 0,8 biên độ nhịp là lỗi → bỏ → dựng lại;
   mẫu lỗi được thay bằng giá trị mô hình rồi khớp lại từng nhịp; chỉ dùng nhịp không có mẫu lỗi quanh đỉnh.
3. Kết quả trên tạo sẵn: phiên có 4–5% gai trước đây 100% phải đo lại, nay đa số dùng được; sai số RMSSD trung vị 2,5 ms
   (phiên sạch 1,5 ms), nhưng có ca lệch tới ~10–20 ms ở người HRV rất thấp → kết quả đã sửa lỗi luôn kèm cảnh báo độ tin cậy.
   Phiên có quá nhiều lỗi vẫn bị loại – AI không “bịa” chỉ số khi không có sóng mạch.

**Dữ liệu thật trên sheet (06/12/2026):** 20 phiên (`P008-1` … `P013-3`) đều bị loại: sau khi bỏ gai, phổ tín hiệu phẳng,
không có đỉnh nhịp tim ổn định – cảm biến chưa ghi được sóng mạch (khoảng 13–18% mẫu là gai, kèm nhiễu chu kỳ 3 mẫu, bão
hòa, giá trị bị làm tròn). `P010-1`, `P011-1`, `P012-1` có 8.400 dòng: thiết bị đã ghi phiên mới trùng mã với 3 phiên giả
lập hôm 17/11; hệ thống giữ dòng ghi sau cùng cho mỗi mốc thời gian (tức dữ liệu của thiết bị). Cần sửa phần cứng/firmware:
thêm **kẹp ngón** cố định áp lực, đọc đủ 3 byte và mặt nạ `0x3FFFF`, lưu `uint32`, chỉ kênh IR, đọc FIFO đúng số mẫu, hạ 10 Hz
bằng trung bình; dùng mã phiên không trùng.

## Bác sĩ AI (trò chuyện)

Tab **Hỏi bác sĩ AI** ở hồ sơ mỗi người bệnh (người bệnh tự đăng nhập: mục “Hỏi bác sĩ AI” trên thanh điều hướng). Trả lời dựa
trên lần đo hợp lệ mới nhất, bảng so chuẩn theo nhóm tuổi/giới, khuyến nghị và xu hướng; lưu lịch sử trò chuyện; nút gợi ý câu
hỏi; luôn khuyên gọi **115** khi người dùng mô tả dấu hiệu cấp cứu; không chẩn đoán, không kê đơn.

- Mặc định: **trợ lý nội bộ** (không cần mạng) – nhận diện câu hỏi về từng chỉ số, kết quả tổng quát, chỉ số bất thường,
  nên làm gì, so với lần trước, cách đo, rung nhĩ, nhóm tuổi.
- Đặt biến môi trường `ANTHROPIC_API_KEY` (tùy chọn `AI_CHAT_MODEL`, mặc định `claude-sonnet-5-5`) để dùng **Claude**: trả lời
  tự do bằng tiếng Việt với toàn bộ kết quả đo làm ngữ cảnh và các quy tắc an toàn ở `app/chat.py`; lỗi mạng → tự quay về trợ
  lý nội bộ. Khi bật, câu hỏi và kết quả đo của người bệnh được gửi tới Anthropic – cần sự đồng ý phù hợp với quy định.

## Phân quyền

- **Người bệnh** (khi được cấp mật khẩu): xem kết quả, đánh giá chỉ số, xu hướng, lịch sử, sửa hồ sơ, tải CSV – chỉ của mình.
- **Nhân viên y tế**: trang đầu (thông báo), danh mục người bệnh, đồng bộ / phân tích lại phiên, xem và sửa hồ sơ người bệnh.
- **Quản trị**: thêm tài khoản (tạo, đặt mã, khóa, đổi vai trò, cấp/đặt lại mật khẩu, xóa), cấu hình đồng bộ, chỉnh ngưỡng
  chỉ số, nhật ký hệ thống.

## Kiểm tra với Google Sheet thật (17/11/2026)

Tab `PPG_10Hz`: 16.800 dòng = 4 phiên (`P008-1`, `P009-1`, `P009-2`, `P009-3`) × 4.200 mẫu, bước 100 ms, mỗi phiên 300/60/60 s –
khớp định dạng; một dòng có `phase = zzzzz` (P009-3, 19,6 s) được bỏ qua. Hệ thống tạo Người bệnh 1–4 nhưng **cả 4 phiên bị
xếp “cần đo lại”** (SQI 0,33–0,57): tín hiệu thô có dấu hiệu lỗi ở thiết bị – giá trị tròn 57344/49152/40960 (bội số 8192)
nhiều gấp 30–350 lần ngẫu nhiên (mất bit thấp khi ghép byte mẫu 18 bit), bão hòa 65535 (ép kiểu 16 bit), 11–28% mẫu rơi đột
ngột, nhiễu tuần hoàn mỗi 3 mẫu (đỉnh phổ 3,33 Hz). Nhịp tim chỉ nổi 4–8 lần trên nền nhiễu sau khi lọc. Cần sửa phần đọc
MAX30102 trên ESP32 (đọc đủ 3 byte, mặt nạ `0x3FFFF`, lưu `uint32`, chỉ kênh IR, hạ 10 Hz bằng trung bình 10 mẫu).

### Dữ liệu giả lập 3 người bệnh (đã ghi thêm vào tab `PPG_10Hz`)

12.600 dòng nối sau 4 phiên cũ (dòng 16.802–29.401), cùng định dạng 10 Hz, 4.200 mẫu/phiên. Sinh bằng
`scripts/sim/gen3.py` (dữ liệu: `scripts/sim/sim3_3_nguoi_benh.csv`) (tạo sẵn từng nhịp có kiểm soát) và đã chạy qua đúng chuỗi phân tích của ứng dụng:

| Phiên | Ý đồ | Kết quả ứng dụng | Thấp / BT / Cao |
|---|---|---|---|
| `P010-1` | chỉ số **thấp** (HRV thấp, Ewing kém – kiểu rối loạn thần kinh tự chủ) | CẦN KHÁM | 8 / 2 / 0 |
| `P011-1` | chỉ số **bình thường** | BÌNH THƯỜNG | 0 / 10 / 0 |
| `P012-1` | chỉ số **cao** (nhịp nhanh 102, LF/HF cao, tăng nhịp khi đứng lớn) | CẦN KHÁM | 0 / 6 / 4 |

Ghi chú 06/12/2026: thiết bị sau đó đã ghi phiên thật trùng các mã này, nên 3 phiên giả lập không còn dùng được trên sheet
(tệp vẫn ở `scripts/sim/`).

Sửa kèm: ở 10 Hz nhịp rất nhanh (>130 lần/phút) chỉ còn 4–5 mẫu mỗi nhịp → nay chấp nhận nhịp 4 mẫu và nới ngưỡng tương quan
theo số mẫu (`r_threshold` trong `ml/ppg_sim.py`), tránh loại oan nhịp ở pha đứng.

## Giới hạn cần biết

- Đã thử đồng bộ trên bản CSV tải từ Google ngày 14/12/2026. Xem doi_chieu_sheet.csv.
- Chuỗi xử lý tín hiệu mới chỉ được thử trên sóng tạo sẵn, chưa trên sóng MAX30102 thật.
- Sheet giới hạn 10 triệu ô: với 4.200 dòng × 4 cột mỗi phiên, chứa được khoảng 595 phiên.
- **Ở 10 Hz, hình thái sóng (ΔT, RI, b/a) kém chính xác hơn 100 Hz** (ΔT dao động ±50–120 ms), nên phần đóng góp thêm của
  hình thái sóng vào dự báo tim mạch gần như mất (AUC đầy đủ 0,962 so với chỉ lâm sàng 0,959). Ngưỡng ΔT ≥ 180 ms cần
  hiệu chỉnh lại trên dữ liệu thật.
- Ở người HRV rất thấp (RMSSD < 15 ms), RMSSD đo ở 10 Hz có thể cao hơn thật vài ms (tối đa ~7 ms trên tạo sẵn).
- Chuỗi 10 Hz được kiểm chứng trên sóng tạo sẵn ghi lại ở 10 Hz; chưa thử trên sóng thật của thiết bị.
- Mỗi tiến trình web có một luồng đồng bộ nền (khóa CSDL bảo đảm không chạy trùng). SQLite cần đặt trên ổ đĩa cục bộ (chế độ WAL);
  nhiều máy chủ thì dùng PostgreSQL.
- Ngưỡng HRV của Nunan 2010 là khoảng giá trị trung bình giữa các nghiên cứu (phần lớn đo bằng điện tâm đồ), không phải bách
  phân vị quần thể và không theo tuổi; ngưỡng ΔT, SQI, rung nhĩ là ngưỡng riêng của đề tài.
- Mô hình học từ dữ liệu tạo sẵn; nhãn nguy cơ tim mạch là điểm tổng hợp giả định, chưa phải biến cố thật. Trên bộ dữ liệu mẫu
  xlsx, lớp “giảm vừa” hầu hết bị xếp “bình thường” (xem trang *Mô hình AI*) – cần dữ liệu thật để hiệu chỉnh.
- Kết nối PostgreSQL đã viết nhưng chưa chạy thử (môi trường xây dựng thiếu psycopg2).
- Chống dò mật khẩu lưu trong bộ nhớ từng tiến trình; triển khai nhiều tiến trình nên đặt giới hạn ở reverse proxy.
