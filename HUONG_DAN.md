**Bản cập nhật đồng bộ ngày 14/12/2026** — Đọc CAP_NHAT.md trước khi chạy.

# SQI kỹ thuật 0,70 • Hướng dẫn nâng cấp

1. Dừng máy chủ, sao lưu CSDL. Làm theo mục Cập nhật Windows bên dưới để chuyển thư mục instance và chạy KHOI_DONG.bat.
2. Mở Google Sheet → Thử SQI · 24 phiên tạo sẵn. Chọn Tính lại để phân tích sóng từ CSV đi kèm. Không cần mạng cho chức năng thử sau khi cài đặt. Không chạy AI, ghi hồ sơ hoặc gửi thông báo ở trang thử.
3. Nếu cần mở bằng Google Sheets, tạo một bảng tính trống riêng, chọn Tệp → Nhập → Tải lên → data/PPG_SIM_24.csv. Thêm data/SQI_SIM_24.csv vào tab khác để đối chiếu. Không ghi đè tab bệnh nhân hoặc đổi nguồn đồng bộ thật. Mã SIM-SQI- được dành riêng cho tạo sẵn, không đưa vào danh mục bệnh nhân.
4. Với phiên cũ, vào Người bệnh → Xem lý do → Kiểm tra 3 pha hiện tại để xem trực tiếp. Muốn lưu lại kiểm tra cho những phiên từng bị từ chối, quản trị viên chọn Kiểm tra lại các phiên chưa đạt → Đồng bộ ngay. Mỗi lượt tối đa 10 phiên. Trạng thái cũ có thể còn hiển thị cho đến khi xử lý xong. Nếu dữ liệu thực trên Sheet đã thay đổi và đủ điều kiện AI, đồng bộ có thể tạo kết quả và thông báo như bình thường.
5. SQI pha ≥ 0,70 được tính 1 pha đạt mốc kỹ thuật. Dòng Đạt SQI kỹ thuật yêu cầu cả 3 pha và toàn phiên đều ≥ 0,70, so sánh trước khi làm tròn. Pha có thể đạt điểm nhưng vẫn thiếu khoảng nhịp để tính một số chỉ số. Điểm toàn phiên được tính riêng, không phải trung bình 3 pha. Dữ liệu mất trên 20% ở pha hoặc tín hiệu phẳng được chấm 0 tại pha đó. Mốc 0,75 là mục tiêu của bộ tạo sẵn, không thay đổi mẫu thật.
6. Mô hình AI vẫn kiểm tra SQI toàn phiên ≥ 0,90 cùng các điều kiện khác. Mốc kỹ thuật 0,70 chưa được kiểm định lâm sàng. Các số liệu của bản cũ trong Bao_cao_PPG.html, ket_qua_moi.csv và kiem_thu là tài liệu đối chiếu lịch sử. Bảng doi_chieu_8_phien.csv so sánh ngưỡng trên điểm lưu cũ, không phải lần đo mới.

# Hồ sơ và chất lượng PPG • Bản cập nhật

## Sau khi khởi động

- Vào Người bệnh, chọn Nhập / sửa ở dòng tương ứng. Nhập bảy thông tin có nguồn xác minh rồi bấm Lưu hồ sơ. Chưa rõ tiền sử bệnh thì giữ Chưa rõ. Không dùng số 0 thay cho thông tin chưa biết. BMI được tính từ chiều cao và cân nặng.
- Để bổ sung hàng loạt, chọn Bổ sung hồ sơ thật bằng CSV → Tải mẫu trống theo session_id. Mẫu chỉ có mã của các phiên đã liên kết. Đặt cột session_id dạng văn bản, giữ nguyên tiêu đề, lưu CSV UTF-8. age là tuổi theo năm hiện tại, male là 1 nam hoặc 0 nữ, height_cm là cm, weight_kg là kg, sbp là huyết áp tâm thu mmHg, dm là đái tháo đường, htn là tăng huyết áp. Hai cột cuối nhận 1 có hoặc 0 không. Không đưa hồ sơ lên bảng chia sẻ công khai. Chỉ nhập trên máy chủ được phép.
- CSV chỉ điền ô trống. Hệ thống từ chối toàn bộ nếu có giá trị mâu thuẫn, mã lạ, trùng mã hoặc số ngoài phạm vi. Việc lưu hồ sơ có thể cập nhật phân tích và thông báo cho các lần đo hợp lệ trước đây.
- Quản trị viên chọn Tạo 24 hồ sơ mẫu riêng để thử. Mã DEMO-HS-01 đến DEMO-HS-24 không chiếm số bệnh nhân thật. Xem ở Dữ liệu mẫu. Bấm lần nữa không nhân đôi. Tệp data/Ho_so_mo_phong_24.csv không phải tệp nhập hồ sơ thật.
- Số lần đo trong danh mục chỉ đếm những kết quả đã lưu. Có 4.200 dòng vẫn có thể chưa đủ điều kiện AI. Chọn Xem lý do để xem trạng thái lưu lần trước hoặc Kiểm tra 3 pha hiện tại để đọc trực tiếp Sheet mà không đổi hồ sơ. Trang này phân biệt điểm toàn phiên, mức giảm do lọc biên độ và các chỉ số từng pha.
- Nếu đã sửa giá trị biên độ mà vẫn giữ nguyên số dòng và thời gian cuối, quản trị viên chọn Kiểm tra lại các phiên chưa đạt rồi Đồng bộ ngay. Bản này đưa các phiên chưa đạt chưa có kết quả vào hàng chờ. Có thể cần nhiều lượt. Phiên đã đủ điều kiện sẽ tạo lần đo và thông báo nội bộ như đồng bộ thông thường. Phiên vẫn dưới ngưỡng sẽ tiếp tục chờ dữ liệu phù hợp. Không dùng nút Phân tích lại từng phiên đã lưu nếu không muốn thay thế kết quả.
- Mốc SQI toàn phiên cho AI vẫn là 0,90. Hồ sơ đầy đủ không khắc phục sai lệch của tín hiệu. Không dùng kết quả tạo sẵn cho quyết định lâm sàng.

# Cập nhật Windows • PPG HRV

1. Dừng tiến trình cũ bằng Ctrl+C. Sao lưu thư mục ứng dụng, đặc biệt thư mục instance hoặc CSDL PostgreSQL. Không chạy hai bản cùng lúc.
2. Giải nén vào thư mục mới. Nếu dùng SQLite mặc định, sao chép nguyên thư mục instance từ bản cũ sang cùng cấp với run.py khi máy chủ đã dừng. Nếu dùng DATABASE_URL, giữ cấu hình kết nối hiện có. Không chạy seed_demo.py trên dữ liệu thật.
3. Nhấp đúp KHOI_DONG.bat. Lần đầu cần Internet. Tệp dùng C:\Python314\python.exe nếu có, tạo .venv_ppg191, cài thư viện và kiểm tra dự đoán của A, A_lite và B trước khi chạy. Không đổi scikit-learn toàn máy. Các lần sau vẫn dùng KHOI_DONG.bat. Nếu chạy trong VS Code, chọn .venv_ppg191\Scripts\python.exe.
4. Mở http://127.0.0.1:5000/admin/models và đăng nhập. Kiểm tra dòng scikit-learn 1.9.1. Không cần huấn luyện lại. Chỉ nạp bộ tệp mô hình đi kèm đáng tin cậy. Nếu việc cài thư viện bị gián đoạn, trong thư mục dự án chạy .venv_ppg191\Scripts\python.exe -m pip install -r requirements.txt rồi mở lại KHOI_DONG.bat.
5. Vào Google Sheet, kiểm tra đúng tab PPG_10Hz, chọn Đồng bộ ngay rồi mở Người bệnh. Mỗi mã hợp lệ trong nguồn tạo một hồ sơ trước khi kiểm tra SQI. Mã 1–60 ký tự chữ Latin, số, dấu chấm, gạch ngang hoặc gạch dưới. Giữ toàn bộ hậu tố, chuẩn hóa in hoa. Mã chỉ khác hoa thường dùng chung hồ sơ. Không dùng tên thật hay số điện thoại làm mã. Tài khoản tự tạo chưa có quyền đăng nhập.
6. Lượt đầu trên CSDL trống đánh số theo thứ tự tự nhiên của mã, ví dụ P2-1 trước P10-1. Lượt sau cấp tiếp số lớn nhất đã dùng. Tên tự đặt được giữ nguyên. Phiên đã xóa có trạng thái ignored không tự nhập lại. Trùng mã nhân viên hoặc dữ liệu tạo sẵn sẽ báo lỗi. Lịch sử từng được gộp theo tiền tố được giữ nguyên khi mã cũ khác mã mới, cần đối chiếu trước khi chuyển hồ sơ.
7. Phiên chưa đạt vẫn có tên trong danh mục và không tạo lần đo AI. Để xem ba pha, mở Google Sheet → Chưa đạt kiểm tra → Xem 3 pha. Không cần nhấn Phân tích lại để tạo hồ sơ.
8. Bộ kiểm thử dùng Flask, SQLite và dữ liệu tạo sẵn. Có thể chạy .venv_ppg191\Scripts\python.exe -m unittest discover -s tests -v. Mô hình huấn luyện bằng tạo sẵn chưa được kiểm định lâm sàng. Không công khai dữ liệu định danh. Kết nối Sheet hiện có đọc qua liên kết, không cung cấp phân quyền Google riêng cho từng hồ sơ.
