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

## Kết quả M0b (05/11, `results/m0b_20261105_091317_557595`)

| Config | Đúng/Sai/Abstain | PA | Code path | Wall |
|---|---|---|---|---|
| v7 (baseline) | 58/1/41 | 0.57 | 6/1/41 | 25 phút |
| v8_fallback | 75/10/15 | 0.65 | 23/10/15 | 26 phút |

- So cặp: abstain→correct 20, abstain→wrong 7, correct→wrong 2, correct→abstain 1. Khớp mô phỏng offline (75/7).
- ~~compute-plan: 47/48 validated (M0: 19/48)~~ **SAI (sửa 05/11):** log M0b ghi compute_plan `unavailable` 57/57 (23 truncated, phần còn lại ToolContractError). Plan chưa từng validated trên dev. Static block 11 lượt (M0 v7: 25). Tràn context 2.
- Code path theo cơ chế: ok 4/1, repaired 10/5, fix_kept 5/3, unreviewed 4/1 (đúng/sai).
- 10 câu sai: 4 là đáp án 0/rỗng (slow_mover, hạn dùng), 2 so cùng kỳ năm trước %, 3 price_effect/debt. Mọi lần chạy code ở M0+M0b: đáp án 0/rỗng đúng 7 / sai 9.

## Bước tiếp: public1000 v8 + biến thể offline

`tools/public_variants.py` sinh từ một run (chỉ logs, không gold) các submission chỉ chuyển câu sang abstain:
- `base` — nguyên run;
- `zero_guard` — code path ra 0/rỗng mà 4B không `ok` → abstain (dev: 0.65 → 0.69, nhưng luật đặt sau khi xem dev);
- `fast_agree` — thêm: fast path có intent rule/LLM không đồng thuận → abstain.

ΔPA giữa hai biến thể × 1000 = (sai bị bỏ − đúng bị bỏ) của đúng các câu thay đổi. Chỉ dùng điểm tổng của portal cho 2–3 quyết định chính sách, không chỉnh theo từng câu.

## Portal 05/11 (biến thể của public run cũ, base 0.286) → M1

| Nộp | PA | Suy ra |
|---|---|---|
| zero_guard | 0.304 | 18 câu 0/rỗng bị bỏ: 18 sai, 0 đúng |
| fast_agree | 0.308 | thêm 262 câu intent không đồng thuận: sai − đúng = 4 (≈133/129) |

Cài đặt (mặc định CLI): `zero_guard`; M1 `--fast_disagree code`. Public run tiếp theo sinh: `base` (v8+M1+zero_guard), `disagree_release_fast` (trả lại đáp án fast cho câu M1 abstain = hành vi cũ trên nhóm đó), `disagree_release_code` (phát hành đáp án code khi code không trùng intent nào). So PA với `base` để chốt cách xử lý nhóm chưa phân giải.
