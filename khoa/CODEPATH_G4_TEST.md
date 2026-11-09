# Đo riêng code path trên G4

Bản mới nhất: `drive_upload_g4_codepath_v1v2_fix_v2/khoa`, sửa sandbox startup,
binding helper/tool và phục hồi slot. Phân tích run cũ tại
`analysis/codepath_v1v2_g4_20261107_031933_078932.md`.

Public submission `diagnostic_general_contracts_v3_public1000/submission.jsonl`
đạt **0.455**, theo điểm người dùng báo. Bản trước đạt 0.374.

Split `codepath_v1v2` lấy từ tổng 200 câu của `samples100` và `samples100_v2`.
Loại câu mà direct contract hiện tại trả lời được, dựa trên câu hỏi và bảng nguồn,
trước khi mở gold. Không chọn theo đúng/sai của đáp án cũ.

Notebook bật `--code_only`: bỏ qua direct contracts và nhánh intent, chạy ba
generator Pandas/schema, typed SQL, decomposition trên toàn bộ split còn lại.
Chế độ này mặc định tắt trong pipeline thông thường. Canonical tables, tools,
prompt code và điều kiện vote vẫn dùng chung với pipeline chính.

## Upload và chạy

Copy nội dung `khoa/drive_upload_g4_codepath_v1v2_fix_v2/khoa` vào
`MyDrive/ZAIC/khoa`, thay các file trùng tên. Gói chỉ chứa code/split;
không cần ZIP, upload model hoặc bảng dữ liệu lần nữa.

Giữ `ZAIC_assets` và bảng train cũ ở `khoa/sample100_v2_data` hoặc
`data_raw/train/data`. Mở `colab_codepath_v1v2_g4.ipynb`, chọn GPU G4,
để `RESUME_RUN_NAME=''`, Run all.

Cấu hình: 6 worker, K=3, tối đa 2 repair mỗi slot (3 lượt sinh/slot),
360 giây/câu, tổng ngân sách inference 7200 giây. Runtime tự lưu cache,
debug, flush Drive và trả GPU khi xong. Thời gian thực tế cần đo trên G4.

## Đọc kết quả

Run mới có prefix `codepath_v1v2_g4_v2_` trong `khoa/results`.

- `evaluation.json`: đúng/sai/abstain, PA của toàn split.
- `evaluation_by_source.json`: tách kết quả các câu từ v1 và v2.
- `code_vote_analysis.json`: từng family, vote threshold, oracle có ít nhất một slot đúng.
- `codepath_route_audit.json`: kiểm tra mọi câu đi `path=code`, bật code_only.
- `logs/`: chương trình, lỗi SQL/Python và các lần repair của từng câu.

Đây là bộ train đã dùng phát triển, với các câu fast trực tiếp bị loại;
PA trên bộ này dùng chẩn đoán code path, không so thẳng với PA 100 câu đầy đủ
hoặc điểm public. Gold chỉ được dùng sau inference.

## Tái tạo

```powershell
python khoa/tools/build_codepath_v1v2_split.py
python khoa/tools/build_codepath_g4_notebook.py
python khoa/tools/build_g4_codepath_upload.py
```

Các builder từ chối ghi đè mặc định; `--refresh` cập nhật đầu ra đã sinh.
Số câu, nguồn và hash nằm trong `codepath_v1v2/manifest.json`.
