# Đo mới theo mã người bệnh

## Nâng cấp trên Windows

1. Dừng ứng dụng cũ và sao lưu CSDL. Giải nén vào thư mục mới. Nếu dùng SQLite mặc định, sao chép thư mục instance cũ vào thư mục mới trước lần mở đầu tiên. Nếu dùng PostgreSQL, giữ cấu hình DATABASE_URL hiện có.
2. Chạy KHOI_DONG.bat rồi đăng nhập bằng tài khoản quản trị viên hoặc nhân viên y tế. Khi khởi động, ứng dụng bổ sung bảng intake_runs. Không cần xóa bảng hoặc đánh số lại.
3. Kiểm tra nguồn Google Sheet và tùy chọn đồng bộ tự động. Ứng dụng hiện đọc CSV từ tab đã cấu hình. Không đặt hồ sơ sức khỏe hoặc thông tin nhận dạng lên bảng công khai.

## Quy trình đo

1. Mở **Đo mới**, nhập mã đầy đủ (ví dụ P008-1), chọn **Tra cứu**. Mã không phân biệt chữ hoa, chữ thường. Giữ nguyên phần sau dấu gạch ngang. Tiền tố DO- và SIM- dành cho hệ thống.
2. Nếu chưa có hồ sơ, nhập tên hoặc ít nhất một chỉ số đã xác minh. Bỏ trống tên để hệ thống đặt tên theo số thứ tự. Nếu đã có hồ sơ, đối chiếu thông tin rồi chỉnh những trường cần thiết. Ô trống giữ lại giá trị cũ, số 0 ở trường có/không vẫn có giá trị.
3. Chọn **Lưu và cấp mã đo trên Sheet**. Hệ thống ghi hồ sơ, tính BMI khi có chiều cao và cân nặng, lưu các chỉ số lâm sàng của lượt và cấp mã riêng dạng DO- kèm 16 ký tự. Mã này chỉ dùng cho một lượt. Không dùng mã lượt thay cho mã người bệnh khi tra cứu.
4. Sao chép đúng mã vừa cấp vào trường session_id của chương trình ghi dữ liệu trước khi đo. Tất cả 4.200 mẫu của lượt này phải cùng mã. Giữ các cột t_ms, phase và amplitude_AU như cũ. Nên bổ sung measured_at để xác định thời điểm đo. Lượt tiếp theo tra cứu lại cùng mã bệnh nhân và cấp mã lượt khác.
5. Thiết bị gửi dữ liệu như trước. Khi bật đồng bộ nền, màn hình chờ tự tải lại sau 15 giây. Có thể bấm **Đồng bộ ngay**. Nếu đã đóng trang, vào tổng quan người bệnh để mở lại một trong năm lượt chờ gần nhất. Khi đủ điều kiện, bấm **Xem kết quả**. Đánh giá chất lượng và điều kiện AI được giữ nguyên.
6. Nếu muốn nhập trực tiếp, ở bước 2 chọn **Lưu và nhập tay / tải tệp**. Cách này không cần nhập mã lượt trên Sheet. Người bệnh tự đăng nhập chỉ được xác nhận mã của mình và dùng chức năng cá nhân.

## Phạm vi

- Phần mềm không tự khởi động cảm biến hoặc thay đổi chương trình ghi Sheet trên thiết bị. Nếu thiết bị chỉ cho phép mã cố định, cần cập nhật phần ghi session_id trước khi dùng nhiều lượt theo quy trình mới.
- Dữ liệu đi từ Sheet về ứng dụng. Chiều cao, cân nặng và thông tin khai tại bước đo lưu trong cơ sở dữ liệu ứng dụng. Không gửi hồ sơ lên Sheet.
- Luồng cũ vẫn đọc session_id thông thường như mã bệnh nhân. Việc ghi trực tiếp trên Sheet ngoài luồng Đo mới không bị khóa. Không tự gán lượt theo người vừa chọn gần nhất trên máy tính.
- Chỉ số khai báo tại lúc cấp mã được dùng cho lượt đó dù hồ sơ cập nhật sau này. Mã DO- không tồn tại hoặc không hợp lệ bị chặn khi nhập mới. Giữ bản sao cơ sở dữ liệu vì đây là nơi liên kết mã lượt với người bệnh.
