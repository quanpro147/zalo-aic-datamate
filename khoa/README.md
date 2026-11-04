# DataMate trong khoa/

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Bàn giao Claude: bắt đầu tại [HANDOFF.md](HANDOFF.md), rồi [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md) (**P0 runner → P1 probe → P2 tools → P3 debt/lot → P4 evaluation**). Các bước này chưa sửa source. Run H200 gần nhất **69/9/22, PA 0.60**, vẫn còn 6 lỗi runner, 16 probe lỗi contract và 0 execution dùng checked tools. CPU suite gần nhất 146/146. Cấu hình GPU giữ nguyên.

Cập nhật 2026-11-03. Code và artifact nằm trong `khoa/`. Dữ liệu gốc (`data_raw/`) và README root giữ nguyên. Lúc inference chỉ đọc questions, rulebook, calendar và business data; gold chỉ dùng ở bước evaluate offline.

## Tài liệu

| File | Nội dung |
|---|---|
| [HANDOFF.md](HANDOFF.md) | **Bắt đầu ở đây**: ràng buộc, thứ tự P0–P4, artifact và prompt mở phiên Claude |
| [H200_SETUP.md](H200_SETUP.md) | Chạy 2 server model trên H200 dùng chung qua SSH tunnel; code/data/kết quả giữ ở local (`khoa/remote/`) |
| [AGENT_FLOW.md](AGENT_FLOW.md) | Flow hiện có theo source, các lỗi chưa sửa và flow dự kiến sau P0–P3 |
| [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md) | Kế hoạch P0–P4 chi tiết, source liên quan, tiêu chí nghiệm thu từng phần |
| [CONTEXT_TOOLS_PROBE.md](CONTEXT_TOOLS_PROBE.md) | API context/tools/probe và giới hạn đã đo trên model thật |
| [STATUS.md](STATUS.md) | Kết quả các run thật, cấu hình đang dùng, kiểm chứng đã có |
| [A10080_SETUP.md](A10080_SETUP.md) | Chạy trên Colab A100 40/80GB, lỗi đã gặp, file cần giữ |
| [analysis/](analysis/) | Phân tích từng run |

Run gần nhất: **69 đúng / 9 sai / 22 abstain, PA 0.60**, 1408.891 giây inference trên H200 ([phân tích](analysis/h200_context_tools_probe100_20261103.md)). Peak 9B/4B **29.19/17.26 GiB**, hai server đã dừng/cleanup. Tập 100 là regression đã xem, không phải holdout mới.

## Chạy local (CPU/mock), từ repo root

```bash
pip install -r khoa/requirements.txt
export PYTHONIOENCODING=utf-8 DATAMATE_CACHE=khoa/.cache_local
python khoa/precache.py --data_dir data_raw/train/data
python -m unittest discover -s khoa/tests
python khoa/run.py --split_dir khoa/samples100 --data_dir data_raw/train/data --out khoa/results/mock/submission.jsonl --backend mock --concurrency 2
python khoa/evaluate.py --answers khoa/samples100/answers.jsonl --questions khoa/samples100/questions.jsonl --predictions khoa/results/mock/submission.jsonl --report khoa/results/mock/report.json
```

Local không chạy Qwen/GPU. Backend mock chỉ kiểm tra flow và chủ động abstain, nên PA = 0 không phản ánh model.

`samples100` cố định seed 2026, phủ 30 doanh nghiệp và 8 kiểu đáp án. Đây là bộ chẩn đoán lấy từ train, không phải holdout độc lập.

## Chạy Colab

Source Colab hiện đã gồm NEXT_FIXES 1–3 (sandbox/static checks, safe code extraction, debt reference IDs), đạt CPU/replay nhưng chưa có GPU score. Verifier policy và GPU profile giữ nguyên.

1. Upload toàn bộ `khoa/` lên `MyDrive/ZAIC/khoa`.
2. Chạy [prepare_assets.ipynb](prepare_assets.ipynb) **một lần trên CPU**: chuẩn bị wheels/lock trên `MyDrive/ZAIC_assets`.
3. Chạy [colab_run.ipynb](colab_run.ipynb) trên A100 40GB:
   - khôi phục venv từ Drive và tải model từ Hugging Face;
   - stage/precache `data_raw/public_test/data`;
   - smoke rồi inference 1000 câu, có resume và không đọc gold/evaluate;
   - validate đủ 1000 ID, tạo `MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl`;
   - lưu debug, dừng server và tự trả GPU.

Chi tiết thao tác ở [PUBLIC_EVAL_COLAB.md](PUBLIC_EVAL_COLAB.md), cấu hình/model cache ở [A10080_SETUP.md](A10080_SETUP.md).

## Mô hình và cấu hình

| | Coder | Verifier |
|---|---|---|
| Model | Qwen/Qwen3.5-9B (Apache-2.0) | Qwen/Qwen3.5-4B (Apache-2.0) |
| KV tuyệt đối | 6 GiB | 1.5 GiB |
| Footprint đo được | 25.62 GiB | 10.12 GiB |

- Tổng tham số hai checkpoint khoảng 14.31 tỉ, dưới trần 15B. Cần đối chiếu lại số tham số, giấy phép và ngày công bố trước khi nộp.
- BF16, text-only, thinking **chỉ bật khi 9B sinh code và 4B verify** (temperature 0.6, top_p 0.95, top_k 20, seed 0; vLLM `--reasoning-parser qwen3`), các bước khác tắt thinking, temperature 0. Từ 2026-11-03; run075509 trở về trước dùng thinking tắt, temperature 0.
- 6 worker, prefill 2048, mỗi câu 300 giây; đường code tối đa 2 lần sinh code, verify 1 lần.
- Máy chấm 2 × 32GB: mỗi model một card, mỗi model < 30 GiB.

## Docker

`predict.sh`:
- đọc `/data`, ghi `/result/submission.jsonl` và `/result/server_logs`; mỗi câu một log ở `/result/logs/`;
- khởi động model offline từ `/models`, mặc định 6 worker;
- trừ thời gian khởi động khỏi 6 giờ và chừa 120 giây cuối.

Chưa build/test image chứa weights, chưa kiểm thử trên 2 × 5090 (HANDOFF T6, đang hoãn trong giai đoạn public test).

`results/`, `server_logs/` và cache bị Git ignore. Muốn phân tích ở máy khác, gửi riêng `debug_bundle.zip`.
