# Private Test V2 trên Colab A100 40 GB

Tập BTC phát hành ngày 27/11/2026 có **500 câu, 17 doanh nghiệp**. Notebook dùng
checkpoint `c0414` và selector 4B ngưỡng `0.95`, cấu hình đã đạt **0.642 PA trên
public**. Số đó là điểm public đã ghi nhận. Private Test V2 sẽ có kết quả riêng.

## Upload và chạy

1. Upload nguyên folder
   [private_test_v2_colab](drive_upload_private_test_v2_a10040/private_test_v2_colab)
   vào `MyDrive/ZAIC/`. Gói khoảng 745 KiB và chỉ có notebook, code, cấu hình.
2. Giữ dữ liệu đã giải nén ở `MyDrive/ZAIC/data_raw/private_test_v2/` hoặc
   `MyDrive/ZAIC/raw_dataset/private_test_v2/`. Folder đúng có
   `questions.jsonl`, `rulebook.md`, `calendar.csv` và `data/pvt_*/`.
   Nếu nằm chỗ khác hoặc có nhiều bản copy, điền đường dẫn trên Colab vào
   `PRIVATE_TEST_V2_DIR`. Ví dụ `/content/drive/MyDrive/tai_lieu/private_test_v2`.
3. Mở `MyDrive/ZAIC/private_test_v2_colab/colab_private_test_v2_a10040.ipynb`,
   chọn **A100** và **Run all**. Lần đầu để trống `RESUME_RUN_NAME`.
   Nếu thư mục dự án không tên `ZAIC`, chỉnh `ROOT` trong ô đầu.

Notebook cần `MyDrive/ZAIC_assets/` của các lượt Colab cũ và hai adapter đã train
trong `MyDrive/ZAIC/khoa/results/`:

- `round4_molab_20261115_from0160/checkpoint-0414` cùng `train_config.json` của run.
- `selector4b_20261110_180828_112799/verifier/adapter_final`.

Lượt nền tải model theo revision đã ghim, merge LoRA BF16 trên SSD, nạp các bảng
của đúng split V2 rồi chạy 9B với 4 workers, KV 10 GiB, CHASE vote K3.
Server 9B dừng trước khi 4B chấm các câu abstain có ứng viên. Notebook kiểm tra
đủ 500 ID, đúng thứ tự câu hỏi và in đường dẫn sau khi xuất file.

## File nộp và resume

Trong `MyDrive/ZAIC/khoa/results/private_test_v2_c0414_<timestamp>/`:

| File | Dùng cho |
|---|---|
| `selector4b/merged/submission_selector_t950/submission.jsonl` | Bản nộp chính 9B + 4B @0.95 |
| `submission.jsonl` | Bản 9B dự phòng sau khi đủ 500 dòng |
| `notebook_failure.txt` và các file `*.log` | Chẩn đoán khi có lỗi |
| `working_submission.jsonl` | Kết quả 9B đang chạy dở để resume |

Colab lưu từng câu của 9B và hiện tiến độ `[đã chạy/500]`. Ngân sách 9B là
4 giờ inference mỗi phiên. Khi chạm trần, phần chưa xử lý được giữ để resume
trong runtime mới. Nếu bị ngắt, điền tên folder đã in vào `RESUME_RUN_NAME`,
giữ nguyên bundle và dữ liệu rồi **Run all**. Nếu 9B đã xuất file hợp lệ,
notebook chuyển thẳng sang bước 4B. `AUTO_RELEASE_GPU=True` flush Drive và trả
GPU khi notebook kết thúc.

Đã kiểm tra local đủ 500 ID khác nhau và chạy tiền xử lý + chuẩn bị bảng thực thi
qua 17/17 doanh nghiệp. Merge, CUDA và inference thật cần được kiểm chứng ở lượt
Colab của bạn.

Tạo lại gói từ snapshot public c0414 đã có ở local bằng
`python khoa/tools/build_private_test_v2_upload.py`.
