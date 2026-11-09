# Chạy lại 23 câu sandbox lỗi, giữ 76 kết quả cũ

Notebook `colab_sandbox_retry23_g4.ipynb` chạy đúng 23 câu abstain vì
`business_init`/`clean_sales_rows` trong run `codepath_v1v2_g4_20261107_031933_078932`.
Không chạy lại 15 câu abstain do code vote và không đổi 61 đáp án đã được trả lời.

Các business: biz_107 (6), biz_110 (5), biz_113 (6), biz_126 (6).
K=3, 2 repair/slot, code_only, 6 worker; có tiến độ [đã xử lý/tổng số].

## Cách chạy

1. Upload/merge nội dung `khoa/drive_upload_g4_sandbox_retry23/khoa`
   vào `MyDrive/ZAIC/khoa`, thay file trùng tên.
2. Giữ bảng dữ liệu cũ và `ZAIC_assets`. Gói khoảng 1.2 MiB, không ZIP/model/bảng.
3. Mở **colab_sandbox_retry23_g4.ipynb**, chọn G4, `RESUME_RUN_NAME=''`, Run all.

Run mới: `khoa/results/sandbox_retry23_g4_<timestamp>`.
Notebook tự chọn/copy dữ liệu của bốn business lên SSD, kiểm tra preparation,
khởi động model, smoke test, inference 23 câu, evaluate, ghép và analyze đủ 99 câu.
Smoke test kiểm tra thêm 3 câu trước lượt inference chính.

## Đọc kết quả

- `evaluation.json`: chỉ 23 câu chạy lại.
- `combined99/submission.jsonl`: 76 đáp án cũ + 23 kết quả mới.
- `combined99/evaluation.json`: đúng/sai/abstain/PA đủ 99 câu.
- `combined99/evaluation_by_source.json`: tách 49 câu v1 và 50 câu v2.
- `combined99/combined_summary.json`: trước/sau, riêng 23 câu, riêng 76 câu giữ lại.
- `combined99/code_vote_analysis.json`: family/oracle/vote trên bộ ghép.
- `combined99/provenance.json`: nguồn baseline/retry cho từng ID.

Merge kiểm tra hash baseline/split, ID không thiếu/thừa/trùng, câu hỏi không đổi,
mọi câu retry đã đi code vote và không có lỗi question-level. Không dùng gold để
chọn giữ đáp án nào: tất cả 23 ID bị thay, kể cả nếu kết quả mới sai hoặc abstain.

Gói baseline nhỏ có sẵn prediction và log vote đã lược bỏ context/code dài;
không phụ thuộc việc thư mục log cũ còn nằm trên Drive. Log đầy đủ của 76 câu cũ
vẫn xem ở run gốc; log 23 câu mới nằm trong run retry. Không sửa run cũ.

Đây là kết quả ghép hai phiên bản runtime để chẩn đoán đủ 99 câu. Nó chưa chứng
minh PA của một lần chạy toàn bộ 99 câu bằng cùng phiên bản mới.

Nếu notebook ngừng trước bước ghép, gửi thư mục retry để đọc lỗi; không dùng
submission chỉ có 23 dòng như kết quả đủ 99 câu.
