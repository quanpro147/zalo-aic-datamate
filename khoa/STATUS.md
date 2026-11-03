# Trạng thái DataMate

Cập nhật 2026-11-03. Code/artifact nằm trong `khoa/`. Đọc theo thứ tự: [HANDOFF.md](HANDOFF.md) (việc cần làm) → [AGENT_FLOW.md](AGENT_FLOW.md) (flow hiện tại và flow đích) → file này → [A10080_SETUP.md](A10080_SETUP.md) (Colab).

## Kết quả model thật

| Run | Phần cứng | Đúng / sai / abstain | PA | Wall 100 câu | Ghi chú |
|---|---|---|---:|---:|---|
| qwen100_20261102_162609_277432 | A100 40GB | 0 / 0 / 100 | 0 | – | 4B OOM; runner cũ ghi abstain. [Phân tích](analysis/qwen100_20261102_162609_277432.md) |
| qwen100_20261102_173949_262542 | A100 80GB | 30 / 7 / 63 | 0.23 | 900 giây | 8 worker; 46 lỗi format review; 9B chiếm 43.6 GiB (không vừa card 32GB). [Phân tích](analysis/qwen100_20261102_173949_262542.md) |
| **qwen100_20261103_025723_858118** | **A100 40GB, chung card** | **40 / 17 / 43** | **0.23** | **2799 giây** | Bản hiện tại. VRAM 25.62 + 10.12 = 35.74 GiB. [Phân tích](analysis/qwen100_20261103_025723_858118.md) |

### Kết luận từ run mới nhất (chi tiết trong file phân tích)

1. **9B sinh code sai là nút thắt.** 49/100 câu không có lần execute nào đúng. Doanh thu đúng 0/7, trong khi helper viết tay khớp 18/18 trên train.
2. **4B review kém.** Bác 47/88 đáp án đúng, duyệt 22/111 đáp án sai. 46 review bị cắt ở 1024 token.
3. **Plan + plan_verify** tốn 21% thời gian model; 4B bác 70/100 plan mà không cải thiện kết quả.
4. 18 câu hết 300 giây. Mô phỏng các chính sách chọn đáp án khác đều ≤ 0.23.

→ Người dùng đã chốt hướng mới: **bỏ plan/plan_verify**, thêm **đường nhanh** (lớp ngữ nghĩa + intent JSON + hàm metric đã kiểm chứng trên train), giữ sinh code làm dự phòng. Xem [AGENT_FLOW.md §2](AGENT_FLOW.md) và [HANDOFF.md](HANDOFF.md).

## Đã triển khai (source hiện tại)

| Thành phần | Hiện trạng |
|---|---|
| Loader/cleaning | CSV/Excel(calamine)/SQLite, chuẩn hoá tiền/ngày/trạng thái, gộp sheet, bỏ dòng trùng trong đơn, cache pickle `CACHE_VERSION=v11`; `precache.py` |
| Profiler/SOP/time | Schema, mẫu, date bounds, mentions; `classify`, `parse_time_expr`, ví dụ code |
| Helpers | Periods, valid_orders/order_flags, count_orders, debt_by_order, checked_merge, shift_mask, round/pct, khớp tên, answer()/unanswerable() |
| Agent | Đã bỏ plan/plan_verify (T1). Đường nhanh: parser luật + 9B `intent` → (lệch thì 4B `intent_verify`) → `metrics.run`; câu hard/kết quả nghi ngờ chạy thêm đường sinh code (T3). Xem [AGENT_FLOW.md §2](AGENT_FLOW.md) |
| Lớp ngữ nghĩa / metric | `semantic.py` (view chuẩn + audit, cache `.semantic-v1.pkl` theo hash source), `metrics.py` (nhóm 1), `intent_rules.py`, `rule_variants.py` (tắt đường nhanh khi rulebook runtime khác train/public) |
| Contracts | Strict JSON schema cho verify/select/intent/intent_verify; issues ≤ 2 × 200 ký tự; 1 lần sửa format; review hỏng/cắt → `unreviewed` (không thành `fix`) |
| Sandbox | Linux: worker giữ bảng theo business + fork mỗi lần chạy; timeout 20 giây |
| Runner | 6 worker, inflight 6, mỗi câu 300 giây, ghi submission + fsync từng câu, resume, dừng khi server chết |
| Launcher | BF16, text-only, prefix cache, KV tuyệt đối (`--kv-cache-memory-bytes`), đo footprint thật, PATH có venv/bin, `VLLM_USE_FLASHINFER_SAMPLER=0`, warmup chat/schema |
| VRAM monitor | NVML theo process family, ngưỡng 30.5 GiB cho mỗi model |
| Setup Colab | Wheels/venv khôi phục từ Drive (dò môi trường tương thích, `uv pip check`); **model tải thẳng từ Hugging Face** xuống SSD (`setup_colab.py fetch-model`), ghim revision theo `ZAIC_assets/models/manifest.json` nếu có |
| Evaluation | `evaluate.py` theo README §5; `samples100/` cố định (seed 2026, 30 business, 8 kiểu) |
| Docker | Có `predict.sh`; chưa build image (T6 hoãn) |

## Cấu hình hiện hành

Nguồn sự thật: `runtime_profiles.py` (`MODEL_BUDGET` dùng chung mọi profile). Người dùng chốt **BF16, KV 9B 6 GiB + 4B 1.5 GiB, 6 worker**.

| Tham số | a10040 (A100 40GB, chung card) | a10080 | conservative (2 × 32GB, mỗi model một card) |
|---|---:|---:|---:|
| Workers / inflight / max_num_seqs | 6 / 6 / 6 | 6 / 6 / 6 | 6 / 6 / 6 |
| Context / prefill coder, verifier | 32768 / 2048, 2048 | như trái | như trái |
| KV tuyệt đối coder / verifier | 6 / 1.5 GiB | 6 / 1.5 GiB | 6 / 1.5 GiB |
| Pool cap (ngưỡng kiểm tra lúc khởi động) | 26.5 / 13 GiB | 29 / 24 GiB | 29 / 24 GiB |
| Startup / runtime reserve | 256 / 512 MiB | 1024 / 6144 MiB | 768 / 2048 MiB |

Khác:

- Thinking tắt ở cả hai model.
- temperature 0, seed 0.
- Mỗi câu 300 giây; mỗi lần execute 20 giây; code budget 1 + 5 gồm B.
- Token output: intent 256, intent_verify 256, verify 384, select 256, code/B 3072, schema_map 1024.

Đo thật ở run025723: footprint 9B 25.62 GiB, 4B 10.12 GiB; mỗi model < 30.5 GiB, nên vừa card 32GB của máy chấm.


## Kiểm chứng trên CPU (source chốt 2026-11-03, trước khi chạy A100)

Đo trên đúng source sẽ upload; `source_changed_during_validation = False` ở cả train và public. Log: [fix_tests.log](validation/fix_tests.log), [fix_metrics_console.log](validation/fix_metrics_console.log), [fix_mock_console.log](validation/fix_mock_console.log); chi tiết ở [metrics_train.json](validation/metrics_train.json), [metrics_public.json](validation/metrics_public.json).

| Kiểm tra | Kết quả |
|---|---|
| Unittest | 91/91 đạt |
| Metric nhóm 1 trên train (3000 câu, rulebook train) | parse 1975/2009 (coverage 98.31%), đúng 1970/1975 (**99.75%**); `T2_ACCEPTANCE True` |
| Mọi category đi đường nhanh trên train | parse 2410/3000, đúng 2398 (99.50%); general 331/336, pharmacy 82/84, staff 14/14 |
| Public (1000 câu, không đọc gold) | nhóm 1 parse 550/606 (90.76%), có kết quả metric 492; mọi category parse 753; 30 + 14 business build views, 0 lỗi |
| Mock100 (`samples100`) | đủ 100 submission/log, 0 lỗi, 83 giây; path: fast 40, fast+code 13, code 47; 0 event plan/plan_verify |
| Đáp án đường nhanh trong mock100, chấm offline với gold | 53/53 đúng (trước khi sửa: 50/53) |
| Helper viết tay so với train | 33/33 ([train_helpers.json](validation/train_helpers.json)) |

**Cảnh báo về con số train.** Các sửa ngày 2026-11-03 dựa trên danh sách câu sai của train, nên 99.75% là ước lượng **lạc quan**, không phải holdout. Mock không kiểm được 9B/4B: MockLLM trả intent bằng chính parser luật nên luôn "agreement". Thước đo thật là run A100 và public leaderboard.

### Các sửa ngày 2026-11-03 (sau khi Codex bàn giao T1–T3)

Không có luật theo business_id/question_id. Hướng ưu tiên: không chắc thì trả `None` để đi đường sinh code, thay vì đoán.

- **Thận trọng hơn (fallback):** công nợ/"còn thiếu", tồn cuối/trong kho, nhập hàng/nhà cung cấp/"nhập trừ bán", "mặt hàng vẫn đang bán mà không bán ra", lý do huỷ, khách theo địa chỉ "ở đường"; câu có/không không ánh xạ được sang boolean; nhắc nhân viên mà không khớp được; so sánh Tết không rõ mốc; xu hướng giảm (metric trend chỉ kiểm tăng).
- **Ngôn ngữ:** alias telex (`trc`, `trawm`, `nhaats`, `nhaapj`, `mawtj hangf`, `tuwf`, `leen`…); phủ định "hok/k/hông/ko kê đơn"; "tiền tươi" = tiền mặt; "mấy phần trăm" không còn bị hiểu là đơn vị `phan`; "từ tháng A đến tháng B" bung đủ các tháng cho list/trend/tháng cao nhất; "Xu hướng … có phải … cao hơn" → trend boolean; "≥ N đơn hàng khác nhau" / "sp xuất hiện" → products_over.
- **Lớp ngữ nghĩa** (`semantic.py`, BUILD hash đổi nên cache view tự build lại): kênh `store/shop/pos/trực tiếp` = tại quầy, `zalo_oa` = zalo; thêm cột kênh `Nguồn đơn`/`Loại bán`; nhóm khách lấy cột `Hạng` trong bảng khách khi cột nhóm chỉ có ≤ 1 giá trị; danh mục nhân viên mã → tên (`views.staff_names`) để khớp câu hỏi theo tên.
- 12 câu train còn sai đều lệch số nhỏ do chi tiết nghiệp vụ (ví dụ size L 2519 so với 2535, tỉ lệ huỷ "tháng này"). Cố ý chưa vá từng câu để tránh overfit.

## Việc còn lại

| Việc | Trạng thái |
|---|---|
| T1 bỏ plan, siết verifier | ✅ |
| T2 lớp ngữ nghĩa + metric nhóm 1 | ✅ |
| T3 intent 9B + đường nhanh | ✅ code + mock; **chưa đo trên model thật** |
| **T4 chạy 100 câu trên A100 40GB** | ⏳ Người dùng chạy: upload toàn bộ `khoa/` lên `MyDrive/ZAIC/khoa`, chạy [colab_run.ipynb](colab_run.ipynb) (profile a10040). Mốc so sánh run025723: 40/17/43, PA 0.23, 2799 giây. Sau run: viết `analysis/<run>.md` (PA theo `path`, intent agreement/`intent_verify`, ma trận verifier, wall time) |
| T5 metric nhóm 2 (công nợ, nhập hàng, tồn kho, giá, lợi nhuận…) | Chưa làm; các câu này hiện đi đường sinh code |
| T6 Docker, 2 × 32GB | **Hoãn** trong giai đoạn public test |

Cần xem kỹ ở run A100: tỉ lệ 9B `intent` bị cắt ở 256 token (câu liệt kê nhiều tháng), tỉ lệ 4B chọn đúng ở `intent_verify`, và warmup có chấp nhận `maxLength` trong schema hay không.

`results/` bị Git ignore; gửi riêng `debug_bundle.zip` khi chuyển máy/agent.
