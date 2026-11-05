# M0 — so 3 cấu hình v7 trên samples100_v2 (Colab A100 40 GB)

Mục tiêu: chọn chính sách code path trước khi tối ưu tiếp ([REVIEW_PLAN_9B_4B.md](REVIEW_PLAN_9B_4B.md) mục 3).

| Tên | Cờ | Ý nghĩa |
|---|---|---|
| `v7` | `--repair_policy verify` | v7 giữ nguyên: bản sửa phải được 4B verify `ok` mới nhận |
| `v7_repair_accept` | `--repair_policy accept` | Chính sách cũ: chỉ verify một lần; bản sửa chạy ra đáp án hợp lệ thì nhận |
| `v7_first_thinking` | `--first_code_thinking` | v7 + bật thinking ở lượt code đầu (timeout lượt đầu 150 s thay vì 100 s, như lượt sửa) |

Mặc định của `run.py` vẫn là v7 (`verify`, không thinking lượt đầu). Hai cờ được ghi vào `public_run_snapshot.json` (`agent_config`) của từng run.

## Cách chạy

1. Upload **toàn bộ folder `khoa` bên trong `drive_upload_m0`** vào `MyDrive/ZAIC/khoa` (thay thư mục cũ, hoặc đổi tên thư mục cũ trước). Package đã có source, split `samples100_v2` và dữ liệu bảng 30 doanh nghiệp (`sample100_v2_data`).
2. Giữ `MyDrive/ZAIC_assets` đã chuẩn bị trước (wheel + model cache).
3. Mở `khoa/colab_m0.ipynb`, chọn **A100 40 GB**, **Run all**. Không cần sửa gì.
4. Bị ngắt: điền `RESUME_RUN_NAME='m0_...'` (tên thư mục trong `khoa/results/`) rồi Run all — cấu hình đã có `evaluation.json` được bỏ qua.

Ước tính 1.5–2.5 giờ. Notebook luôn dừng server, flush Drive và trả GPU ở cuối.

## Kết quả

`MyDrive/ZAIC/khoa/results/m0_<thời gian>/`:

- `m0_comparison.md` — bảng đúng/sai/abstain/PA, số verify, `unreviewed`, độ đúng của đáp án code đầu tiên, p50/p95 thời gian; chuyển đổi từng câu so với `v7`.
- `m0_comparison.json` — chi tiết theo nhóm câu, path × outcome, lý do `code_fallback`.
- `<cấu hình>/` — submission, logs từng câu, evaluation.json, debug bundle.

Chạy lại so sánh ở local sau khi tải về: `python khoa/tools/compare_m0.py --split_dir khoa/samples100_v2 --out <m0_dir> v7=<m0_dir>/v7 v7_repair_accept=<m0_dir>/v7_repair_accept v7_first_thinking=<m0_dir>/v7_first_thinking`.

## Đọc kết quả

- n = 100: chênh PA dưới khoảng 0.05 là nhiễu sampling. Đọc số câu chuyển đổi (`correct->abstain`, `wrong->correct`…) và các câu chỉ khác ở code path.
- `unreviewed` > 5% thì làm M2 (verify không làm mất đáp án) trước khi kết luận về chính sách.
- Gold chỉ đọc sau inference (`evaluate.py`, `compare_m0.py`). samples100_v2 là dev set từ train (cùng 30 doanh nghiệp), không phải holdout.

## Kết quả M0 (05/11, `results/m0_20261105_061244_015139`)

| Config | Đúng/Sai/Abstain | PA | Wall 100 câu |
|---|---|---|---|
| v7 | 58/1/41 | 0.57 | 25 phút |
| v7_repair_accept | 64/6/30 | 0.58 | 25 phút |
| v7_first_thinking | 56/1/43 | 0.55 | 33 phút |

- Fast path 52/52 đúng ở cả 3; toàn bộ thua ở 48 câu code path (v7: 6/1/41). 17 câu v7 abstain có đáp án chạy ra đúng.
- 4B trên code path (v7): `ok` → 8 đúng/1 sai; `fix` → 22 đúng/10 sai. `fix` không phân biệt được (69% vs base 73%).
- Mô phỏng offline trên log v7 (ok → A; fix → sửa, chạy được thì nhận, không thì giữ A): 75/7/18, PA ≈ 0.68.
- Hỏng trước khi chạy: 72 code bị static check chặn (`from helpers import tools/AS_OF`, `return` ngoài hàm, `P.date`…); compute-plan timeout 30 s ở 28/48 câu; 6 lượt sửa tràn 32k context.
- Thinking lượt đầu: chậm hơn 31%, 9 ReadTimeout, không lợi PA → không dùng.

## M0b — `v8_fallback` (một cấu hình, baseline có sẵn)

Không chạy lại v7: `m0_baseline/v7` (submission + logs + evaluation của M0) được đóng gói và dùng để so cặp.

Thay đổi so với v7:
1. `--repair_policy fallback`: 4B `ok` → nhận; `fix` → sửa một lần, sửa chạy ra đáp án thì nhận (không verify lại), sửa không chạy → giữ đáp án đã review; 4B `unreviewed` không chặn. Hết thời gian trước lượt sửa → giữ đáp án.
2. `code_normalization`: bỏ `from helpers|tables|tools|runtime import <tên runtime>`; bọc chương trình có `return` ngoài hàm vào một hàm (không bọc nếu gán lại biến runtime/helper/bảng, có `global` hoặc `import *`). Ghi audit vào `code_normalizations`. Replay trên log M0: 40/72 code bị chặn nay qua static check.
3. compute-plan timeout 30 → 60 s.
4. Feedback cho lượt sửa: chỉ code, answer, error (2000 ký tự cuối), stdout (1500), tool call lỗi, review — bỏ `independent_evidence`/`helper_trace` (verifier vẫn nhận đủ).

Chạy: upload `drive_upload_m0b/khoa` → `MyDrive/ZAIC/khoa`, mở `khoa/colab_m0b.ipynb`, A100 40 GB, Run all (~35–50 phút). Kết quả: `khoa/results/m0b_<thời gian>/m0_comparison.md`.

Đọc: cần code path đúng ≫ sai (hoà vốn 50%); `correct->wrong` và `abstain->wrong` là chi phí của fallback. samples100_v2 cùng 30 doanh nghiệp với train → vẫn cần một lần public để đo câu sai trên doanh nghiệp mới.
