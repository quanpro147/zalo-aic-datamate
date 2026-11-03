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
| Agent | Flow hiện tại ở [AGENT_FLOW.md §1](AGENT_FLOW.md) (còn plan/plan_verify; sẽ bỏ) |
| Contracts | Strict JSON schema cho plan_verify/verify/select; 1 lần sửa format; salvage review bị cắt |
| Sandbox | Linux: worker giữ bảng theo business + fork mỗi lần chạy; timeout 20 giây |
| Runner | 6 worker, inflight 6, mỗi câu 300 giây, ghi submission + fsync từng câu, resume, dừng khi server chết |
| Launcher | BF16, text-only, prefix cache, KV tuyệt đối (`--kv-cache-memory-bytes`), đo footprint thật, PATH có venv/bin, `VLLM_USE_FLASHINFER_SAMPLER=0`, warmup chat/schema |
| VRAM monitor | NVML theo process family, ngưỡng 30.5 GiB cho mỗi model |
| Setup Colab | Wheels/venv khôi phục từ Drive (dò môi trường tương thích, `uv pip check`); **model tải thẳng từ Hugging Face** xuống SSD (`setup_colab.py fetch-model`), ghim revision theo `ZAIC_assets/models/manifest.json` nếu có |
| Evaluation | `evaluate.py` theo README §5; `samples100/` cố định (seed 2026, 30 business, 8 kiểu) |
| Docker | Có `predict.sh`; chưa build image |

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
- Token output: plan 1024, plan_verify 512, verify 1024, select 768, code/B 4096 (sẽ đổi theo AGENT_FLOW §2).

Đo thật ở run025723: footprint 9B 25.62 GiB, 4B 10.12 GiB; mỗi model < 30.5 GiB, nên vừa card 32GB của máy chấm.

## Kiểm chứng đã có

- 54 test CPU/mock đạt (`python -m unittest discover -s khoa/tests`).
- Helper khớp train 33/33 (18 doanh thu, 13 tỉ lệ huỷ, 2 trung bình đơn): [train_helpers.json](validation/train_helpers.json).
- biz_124 sau dedupe: doanh thu 5/2025 = 346.554.700, 7/2025 = 328.957.800 (khớp gold).
- Gợi ý kiểu bằng từ khoá đúng 91.87% trên 3000 câu train (không phải accuracy giải bài).

## Việc còn lại

Theo thứ tự trong [HANDOFF.md](HANDOFF.md):

- T1: bỏ plan, siết verifier.
- T2: lớp ngữ nghĩa + hàm metric + kiểm chứng trên train bằng CPU.
- T3: intent + tích hợp đường nhanh.
- T4: chạy lại 100 câu.
- T5: metric nhóm 2.
- T6: Docker và 2 × 32GB.

`results/` bị Git ignore; gửi riêng `debug_bundle.zip` khi chuyển máy/agent.
