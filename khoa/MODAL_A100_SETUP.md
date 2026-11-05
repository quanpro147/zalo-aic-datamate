# Việc cần làm ngày mai để chạy Modal A100 40GB

Ngày lưu: 2026-11-04.

Người dùng cần làm:

1. Đăng nhập Modal, kiểm tra workspace còn khoảng 30 USD included compute và đặt spend limit 29–30 USD.
2. Trên máy local chạy `python -m pip install modal`, sau đó `modal setup`; không gửi token vào chat.
3. Xác nhận cho phép upload source và `public_test` vào private Modal Volume, tạo App/Image/Volumes, tải hai checkpoint public, chạy A100 40GB, tải kết quả về và dừng tài nguyên.
4. Tin nhắn tiếp tục đề nghị: “Đã đăng nhập Modal. Cho phép upload source và public_test vào private Modal Volume, triển khai và chạy full1000 trên A100 40GB. Giới hạn chi phí 30 USD.”

Phần agent sẽ làm sau xác thực: tạo launcher trong `khoa/`, cache models/image/compile assets ngoài GPU, smoke test, chạy full1000 có resume/commit, theo dõi, validate đủ ID, tải submission/log/debug về local và cleanup. Không dùng Shared Endpoints. Giữ profile `a10040`, hai model chung một GPU, mỗi model dưới 30 GiB.

Ước tính theo giá đã đối chiếu: A100 40GB khoảng 2,10 USD/giờ; run cũ gần 4 giờ, nên một full run cùng setup dự kiến nằm dưới 30 USD nhưng chưa được đảm bảo trước khi chạy thật. Modal dashboard/credit là nguồn quyết định.
