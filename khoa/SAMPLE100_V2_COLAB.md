# Diagnostic sample100_v2 trên Colab A100 40GB

## Bộ câu hỏi

- Split: `samples100_v2`.
- Seed: `20261105`.
- 100 câu training-only, phủ 30 doanh nghiệp.
- Trùng ID với `samples100`: **0/100**.
- Hash questions: `6bb61e2cd6b7b75f37642b94909a6acdd07da1111980e72dfb09b07855a8bbc6`.
- Gold chỉ dùng sau inference để đánh giá offline. `run.py` không đọc `answers.jsonl`.
- Đây là development/regression set đã lấy từ train, không phải holdout và không dự báo trực tiếp public/private PA.

## Folder upload

Upload folder `khoa` bên trong `drive_upload_sample100_v2` vào `MyDrive/ZAIC/khoa`. Package này chứa source, split và toàn bộ dữ liệu bảng cần cho 30 doanh nghiệp tại `sample100_v2_data`; không cần copy `data_raw/train` riêng.

Giữ `MyDrive/ZAIC_assets` đã chuẩn bị trước đó để restore venv/checkpoints nhanh. Sau đó mở `khoa/colab_sample100_v2.ipynb`, chọn A100 40GB và Run all. Để `RESUME_RUN_NAME=''` cho source/run mới.

Notebook sẽ:

1. Xác nhận đúng A100 40GB và đúng 100 câu.
2. Restore environment/model từ `ZAIC_assets`.
3. Stage dữ liệu đóng gói lên SSD và precache.
4. Khởi động hai model cùng GPU theo profile `a10040` không đổi.
5. Warmup, smoke, chạy 100 câu, canonicalize đủ output.
6. Chỉ sau inference mới chạy `evaluate.py`, ghi `evaluation.json` trong run.
7. Xuất debug bundle, dừng server, flush Drive và unassign runtime trong `finally`.

Kết quả nằm tại `MyDrive/ZAIC/khoa/results/sample100v2_<timestamp>/`. Không có bước copy sang `SUBMIT_PUBLIC`.
