# Chạy public eval 1000 câu trên Colab Pro A100 40 GB

> **Source hiện hành 2026-11-04:** dùng package `drive_upload_v7/khoa`, để `RESUME_RUN_NAME=''` vì manifest/plan/verifier contracts đã đổi. Source gồm `business-manifest/1`, `compute-plan/1`, registry primitive có version và verifier claim checks; xem [PLANNING_ASSETS.md](PLANNING_ASSETS.md). Không dùng lại `drive_upload_v3` hoặc resume run trước thay đổi này. GPU profile A100/model/KV/workers/context vẫn giữ nguyên.

> **Bản sau PA0.286:** [GENERALIZATION_RELEASE.md](GENERALIZATION_RELEASE.md). Phải tạo run mới (`RESUME_RUN_NAME=''`) vì source/schema/policy đã đổi; không resume output cũ. GPU profile/model/cache và định dạng file nộp giữ nguyên. Điểm mới chỉ biết sau khi người dùng chạy Colab và portal chấm.

Cập nhật 2026-11-04. Đây là luồng hiện hành thay cho H200. Notebook cần chạy là `khoa/colab_run.ipynb`; nó chỉ inference trên `data_raw/public_test`, không đọc gold và không gọi `evaluate.py`.

## Kết quả tạo ra

Sau khi thành công, file cần upload lên portal là:

```text
MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl
```

Bản cùng nội dung và toàn bộ log nằm tại:

```text
MyDrive/ZAIC/khoa/results/public1000_<timestamp>/
├── submission.jsonl                 # file nộp đã canonicalize
├── submission_manifest.json         # SHA256, số dòng và phân bố type
├── working_submission.jsonl         # kết quả ghi tăng dần, dùng để resume
├── working_submission.jsonl.run.json
├── run_status.json
├── public_workflow_status.json
├── logs/<question-id>.json
├── server_logs/
└── debug_bundle.zip
```

Portal chỉ cần `submission.jsonl`, không upload `debug_bundle.zip` hay manifest. Manifest dùng để tự kiểm và đối chiếu checksum.

## Điều kiện trước khi chạy

1. Drive có toàn bộ repo tại `MyDrive/ZAIC`, gồm source mới trong `khoa/` và `data_raw/public_test`.
2. `data_raw/public_test` có đúng `questions.jsonl`, `rulebook.md`, `calendar.csv`, `data/`; không có `answers.jsonl`.
3. Đã chạy `prepare_assets.ipynb` một lần trên CPU để tạo wheelhouse trong `MyDrive/ZAIC_assets`.
4. Chọn Colab Pro GPU A100 40 GB. Notebook kiểm tra VRAM từ 38000 đến dưới 70000 MiB để tránh chọn nhầm profile.

## Cách chạy mới

1. Mở `khoa/colab_run.ipynb` và chỉnh `ROOT` nếu Drive không phải `MyDrive/ZAIC`.
2. Lần đầu để `RESUME_RUN_NAME=''`.
3. Chọn **Runtime → Run all**.
4. Notebook khôi phục venv, tải hai model vào SSD, stage `public_test/data`, precache, khởi động/warmup server, smoke 3 câu rồi chạy 1000 câu.
5. Khi đủ 1000 kết quả, `prepare_submission.py` kiểm tra ID/type/value, bỏ mọi field debug, sắp đúng thứ tự questions và atomically tạo `submission.jsonl` UTF-8 không BOM.
6. Workflow dừng cả hai server trong `finally`, lưu compile cache/debug, flush Drive và `runtime.unassign()` để trả GPU.

Không có bước chấm điểm vì public không có gold. Không dùng báo cáo PA từ samples100 để mô tả kết quả public.

## Resume nếu Colab bị ngắt

Mỗi dòng được flush và `fsync` ngay khi hoàn thành. Nếu runtime mất giữa chừng:

1. Vào `MyDrive/ZAIC/khoa/results/`, lấy tên thư mục `public1000_<timestamp>` vừa chạy.
2. Trong notebook điền, ví dụ:

```python
RESUME_RUN_NAME='public1000_20261104_153000_123456'
```

3. Run all lại. `run.py --resume` chỉ giữ record JSON hoàn chỉnh, kiểm input/config/source hash và tiếp tục các ID chưa có.

Nếu source hoặc cấu hình đã đổi, workflow từ chối resume; phải để trống `RESUME_RUN_NAME` và tạo run mới. Không trộn kết quả sinh bởi hai phiên bản source.

## Cấu hình A100 40 GB giữ nguyên

| Tham số | Giá trị |
|---|---:|
| Model | Qwen3.5-9B + Qwen3.5-4B, BF16 |
| GPU layout | cả hai trên GPU0 |
| KV 9B / 4B | 6 / 1.5 GiB |
| Worker / inflight / sequence | 6 / 6 / 6 |
| Context | 32768 |
| Prefill 9B / 4B | 2048 / 2048 |
| Trần mỗi model | dưới 30 GiB |
| Câu | 300 giây |
| Toàn inference | 19800 giây (5,5 giờ) |
| Code / verify | tối đa 2 / 2; repair cũng cần review |

Khi hết ngân sách toàn cục, runner ghi `abstain` cho phần còn lại để file vẫn đủ 1000 câu. Cấu hình này phản ánh giới hạn mỗi model trên máy chấm 2 × 32 GB; không tăng KV chỉ vì A100 có 40 GB.

## Cổng kiểm trước khi tạo file nộp

`prepare_submission.py` bắt buộc:

- đúng 1000 question ID, không thiếu/thừa/trùng;
- `type` thuộc number/percent/string/date/boolean/list/table/unanswerable/abstain;
- kiểu và shape của `answer` hợp lệ, số hữu hạn, JSON không NaN;
- chỉ giữ `id`, `type`, `answer` và `reason` hợp lệ;
- một JSON object mỗi dòng, UTF-8 không BOM;
- output theo đúng thứ tự `questions.jsonl` và được ghi atomically;
- manifest ghi SHA256 input, working output và submission.

Workflow từ chối split có `answers.jsonl`; gold không được đọc trong inference hoặc finalizer.

## Nếu workflow báo lỗi

Không upload file nếu thiếu `submission_manifest.json` hoặc manifest không ghi `questions=predictions=1000`, `missing=extra=0`. Xem lần lượt:

1. `public_workflow.status.json` và `public_workflow.log` của notebook;
2. `public_workflow_status.json` của orchestrator;
3. `server_logs/coder.log`, `verifier.log`, `stop_status.json`;
4. `run_failure.json`, `inference.log`, log từng câu;
5. `debug_bundle.zip` để chuyển về local phân tích.

Nếu lỗi service/runtime, dùng resume cùng thư mục. Nếu lỗi source/config/validation, sửa rồi tạo run mới; không cưỡng ép ghép output cũ.

## Phạm vi thay đổi

Đoạn NEXT_FIXES/debt binder này là lịch sử của source public1000 cũ. Source hiện hành đã thay binder bằng compute plan tổng quát và evidence verifier; vẫn chưa có PA/model run mới, vì vậy CPU/mock acceptance không được diễn giải thành accuracy.

Kiểm local: **197/197 unit tests đạt**; synthetic mock100 0 lỗi; mock runner/finalizer ghi đủ 1000/1000 ID, missing/extra 0. Mock dùng abstain và không đo chất lượng. Receipts: [NEXT_FIXES](validation/next_fixes_acceptance.json), [public workflow](validation/public1000_acceptance.json).
