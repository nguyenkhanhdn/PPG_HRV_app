# Phân tích chỉ số và lịch sử

Sau khi nâng cấp, vào Google Sheet → Đồng bộ ngay. Với phiên có đủ dữ liệu trên tab, ứng dụng tự bổ sung bộ chỉ số khi đồng bộ. Nếu còn nhiều lượt, chờ các chu kỳ tự động kế tiếp. Không xóa CSDL hoặc bấm phân tích lại từng lượt.

Vào Người bệnh → Lịch sử. Nhịp tim, SDNN, RMSSD, E–I, tỷ số 30:15 được so sánh khi có đủ dữ liệu. Số trong ngoặc là chênh lệch trong cùng nhóm, không phải kết luận tốt hơn hay xấu đi. Khi thiếu ngày giờ, kiểm tra thứ tự dòng trên Sheet. Không suy ra chỉ số đã mất từ một điểm SQI tổng.

Các lượt cũ dùng chung mã được tách khi đồng hồ trở về 0, có đủ ba pha và đúng 4.200 mẫu cách nhau 100 ms, tín hiệu khác nhau. Giữ nguyên thứ tự các dòng gốc. Với lượt mới, dùng Đo mới để mỗi lần có mã riêng. Nếu dữ liệu trùng hoặc thiếu, kiểm tra nguồn trước khi gán cho bệnh nhân.

# Danh sách Người bệnh

Dừng ứng dụng và sao lưu CSDL. Giải nén vào thư mục mới, chuyển bản sao instance nếu dùng SQLite mặc định. Nếu dùng PostgreSQL, giữ cấu hình kết nối. Chạy KHOI_DONG.bat rồi chọn Người bệnh. Bản này không cần xóa hay nhập lại dữ liệu. Hướng dẫn bắt đầu đo trong DO_MOI.md.

- Cần bổ sung hồ sơ xuất hiện riêng tại ô thông tin cơ thể. Bấm vào dòng này để xem các mục còn thiếu và cập nhật. Dấu * chỉ giá trị tự điền để tham khảo.
- Đã phân tích chỉ số áp dụng khi đủ thông tin để so với ngưỡng tham chiếu nhưng chưa có kết quả AI. Bấm Chi tiết kết quả đo để xem các chỉ số, khoảng tham chiếu, đề xuất và lý do.
- Cần đo lại khi điểm kỹ thuật toàn phiên hoặc một pha dưới 0,70, hoặc khi lượt đo bị dừng giữa chừng.
- Đã phân tích khi hệ thống đã có kết quả hợp lệ. Nhãn xanh này phản ánh quy trình xử lý. Mức từng chỉ số được thể hiện riêng.
- Tín hiệu thử được gắn nhãn nguồn, có nhóm lịch sử riêng, không được sử dụng để đánh giá xu hướng sức khỏe của bệnh nhân.
- Chọn Số lần đo → Lịch sử để đối chiếu lượt gần nhất với các lượt trước. Kết quả đã lưu và lượt Sheet tương ứng được đếm một lần.
- Ưu tiên thời gian đo. Nếu Sheet không có measured_at, dùng thứ tự dòng trong Sheet và ghi rõ thiếu giờ. Khi so với lần nhập tay, dùng thời điểm hệ thống nhận phiên nếu không có giờ đo.
- Nhịp nghỉ, SDNN, RMSSD và huyết áp tâm thu được hiển thị khi có giá trị phù hợp. Huyết áp tâm thu lấy từ hồ sơ tại lần phân tích. Nếu còn thiếu thông tin, có thể chưa phân loại được một số chỉ số.
- Các ngưỡng và mô hình giữ nguyên. Tại Chi tiết kết quả đo, xem điểm SQI, các điều kiện AI và thông tin từng pha nếu có.
**Bản Đo mới** — Xem DO_MOI.md để cập nhật và đo nhiều lần cho một người bệnh.

# Khớp mã và xếp phiên gần nhất

1. Dừng ứng dụng cũ và sao lưu cơ sở dữ liệu. Giải nén bản mới riêng. Với SQLite mặc định, sao chép thư mục instance cũ trước khi chạy KHOI_DONG.bat. Với PostgreSQL, giữ cấu hình kết nối.
2. Chọn Google Sheet → Đồng bộ ngay. Mở Người bệnh và bấm số ở cột Lượt Sheet để xem đúng các lượt theo mã. Hồ sơ hiển thị tối đa năm lượt gần nhất cho quản trị và nhân viên. Bấm vào tiêu đề để mở tất cả.
3. Hai danh sách có bộ chọn thứ tự và số dòng. Chọn Áp dụng. Mặc định 25 dòng. Nếu Sheet có cột measured_at, dùng thời điểm bắt đầu của phiên, ưu tiên phiên có thời gian. Nếu thiếu, dòng đầu phiên ở phía dưới được xem là mới hơn. Cột Cập nhật là thời gian xử lý. Không sắp lại các dòng thô nếu muốn giữ thứ tự ghi.
4. Bảng Google Sheet thể hiện tab đang dùng. Lịch sử chỉ số của người bệnh gồm cả những lượt đã lưu trước đó.
5. Mã đầy đủ được so khớp không phân biệt hoa thường. Mã cũ vắng trên Sheet chỉ được khôi phục tự động cho hồ sơ Sheet chưa cấp đăng nhập, có đúng một mã đích trống, cùng liên kết người bệnh và kết quả đã lưu, không có mã phiên khác trong lịch sử. Thao tác ghi nhật ký restore_code. Không ghép theo STT hoặc tên.
6. Người bệnh → Chưa khớp Sheet → Đối chiếu mã dành cho quản trị. Kiểm tra danh tính và sửa trường Mã rồi lưu. Mã đã có người sở hữu không được dùng lại. Không đổi mã nếu chưa rõ nguồn. Không tự chuyển lịch sử điều trị giữa tài khoản.
7. doi_chieu_ma.csv là kết quả đối chiếu bản Sheet ngày 14/12/2026. Các con số này không phải kết quả đọc cơ sở dữ liệu trên máy của người dùng.

# Đồng bộ hồ sơ theo session_id

Dừng máy chủ, sao lưu CSDL, giải nén vào thư mục mới. Nếu dùng SQLite mặc định, chuyển bản sao instance trước khi chạy KHOI_DONG.bat. Mở Google Sheet → Đồng bộ ngay. Vào Người bệnh → Hồ sơ theo mã Sheet hoặc mở Hồ sơ bên cạnh tên trong danh sách phiên.

Giữ bốn cột tín hiệu hiện có. Thêm các cột sau vào cùng tab nếu có thông tin thực tế. Có thể ghi tại một dòng của mã tương ứng. Không cần chép lặp 4.200 lần.

- age (tuổi) hoặc birth_year (năm sinh)
- male (1 nam, 0 nữ) hoặc Giới tính (Nam, Nữ)
- height_cm (chiều cao cm), weight_kg (cân nặng kg)
- sbp (huyết áp tâm thu mmHg)
- dm (đái tháo đường), htn (tăng huyết áp). Dùng 1 khi có, 0 khi không, bỏ trống khi chưa biết.

Không đưa thông tin sức khỏe lên bảng chia sẻ công khai. Dùng nguồn được kiểm soát quyền truy cập hoặc nhập trực tiếp trong phần hồ sơ.

Các trường hợp lệ từ phiên đo được đồng bộ vào ô trống hoặc ô vẫn giữ giá trị lần đồng bộ trước. Không tự thay nội dung đã sửa tay. Dữ liệu xung đột hoặc ngoài phạm vi cần đối chiếu. Xóa ô trên Sheet không xóa giá trị đã lưu.

Dấu * chỉ giá trị do phần mềm tự điền để xem trước, kể cả BMI tính từ chỉ số đó. Không ghi vào CSDL người bệnh, không dùng cho AI. Khi xem hồ sơ, ô nhập thật vẫn trống cho tới khi có số liệu. Sóng tạo sẵn chỉ có hồ sơ đối chiếu, không tự tạo bệnh án. Những hướng dẫn về bộ lọc ở bản trước đã được thay bằng danh sách chung.

# Hiển thị mã người bệnh và nhịp nghỉ

Dừng ứng dụng, sao lưu dữ liệu, giải nén vào thư mục mới và chuyển bản sao instance nếu dùng SQLite mặc định. Chạy KHOI_DONG.bat. Vào Google Sheet → Đồng bộ ngay để cập nhật các lượt cũ. Nếu có nhiều phiên chưa xử lý, chờ các lượt đồng bộ kế tiếp.

- Phiên hiển thị mã gốc. Các dòng trùng mã dùng chung hồ sơ mẫu, phân biệt bằng dòng trên Sheet. Tên đã lưu được ưu tiên.
- Người bệnh → Hồ sơ tạo sẵn theo mã Sheet có 24 hồ sơ minh họa. Tệp data/Ho_so_mau_Sheet.csv chỉ dùng thử. Không nhập thông tin minh họa vào hồ sơ thật.
- Trạng thái chỉ mô tả nhịp tim lúc nghỉ, tính bằng 60.000 chia cho meanNN (ms) của pha nghỉ. So sánh trước khi làm tròn theo ngưỡng HR đang cấu hình. Mặc định cho người lớn, dưới 60 là Thấp, từ 60 đến 100 là Bình thường, trên 100 là Cao. Tham khảo https://www.heart.org/en/health-topics/high-blood-pressure/the-facts-about-high-blood-pressure/all-about-heart-rate-pulse
- Màu xanh cho Bình thường, vàng cam cho Cao và Thấp. Chi tiết chứa đề xuất và SQI. Ô trống khi không đủ dữ liệu, chưa đạt SQI kỹ thuật, dữ liệu thay đổi chưa tính lại hoặc thuộc lịch sử. Trạng thái không đánh giá toàn bộ sức khỏe và không thay thế kết quả AI.
- Bản dữ liệu ngày 14/12 gồm 24 lượt tạo sẵn và 3 lượt chưa xác minh nguồn. Xem bảng đối chiếu trong doi_chieu_sheet.csv.

# Đồng bộ Google Sheet ngày 14/12/2026

1. Dừng ứng dụng cũ. Sao lưu cơ sở dữ liệu và cấu hình. Giải nén vào thư mục mới. Nếu dùng SQLite mặc định, sao chép thư mục instance cũ sang thư mục mới trước lần khởi động đầu tiên. Nếu dùng máy chủ CSDL, giữ nguyên cấu hình kết nối đã sao lưu.
2. Chạy KHOI_DONG.bat trên Windows. Đăng nhập quản trị, mở Google Sheet, kiểm tra gid=1684950532, chọn Đồng bộ ngay. Chờ báo thành công. Mỗi lần đồng bộ tải CSV toàn tab nên có thể lâu hơn trước.
3. Mở Tạo sẵn hoặc Kiểm tra toàn phiên rồi chọn Xem 3 pha. Lịch sử ngoài tab giữ các mã cũ. Không cần xóa hồ sơ. Hồ sơ tạo trước bản sửa vẫn cần đối chiếu nguồn trước khi sử dụng.
4. Đối chiếu doi_chieu_sheet.csv với tab tại thời điểm kiểm tra. Dòng 2–100801 khớp 24 chuỗi biên độ mẫu. Dòng 100802–113401 là ba lượt P014 chưa xác minh nguồn. Các số dòng thay đổi nếu sắp xếp lại bảng.

Nhận diện mẫu dựa vào tiền tố SIM-SQI- hoặc chuỗi 4.200 giá trị biên độ trùng hoàn toàn với mẫu đi kèm. Nếu đổi cả mã và nội dung, hệ thống có thể không nhận ra. Hãy tách riêng tab thử và tab người bệnh. Mỗi lượt cần có mã riêng và giữ thứ tự thời gian. Không dùng điểm SQI để xác minh danh tính hay nguồn gốc.

Ngưỡng 0,70 chỉ dùng kiểm tra kỹ thuật. AI vẫn yêu cầu toàn phiên từ 0,90 cùng các điều kiện khác. Các báo cáo cũ trong gói chỉ dùng tham khảo lịch sử.
