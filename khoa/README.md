# DataMate trong khoa/

Cập nhật 2026-11-03. Code và artifact nằm trong `khoa/`. Dữ liệu gốc (`data_raw/`) và README root giữ nguyên. Lúc inference chỉ đọc questions, rulebook, calendar và business data; gold chỉ dùng ở bước evaluate offline.

## Tài liệu

| File | Nội dung |
|---|---|
| [HANDOFF.md](HANDOFF.md) | **Bắt đầu ở đây**: ràng buộc, việc cần làm T1–T5 (T6 hoãn), tiêu chí nghiệm thu, prompt cho agent |
| [AGENT_FLOW.md](AGENT_FLOW.md) | Flow hiện tại (§1) và flow đích đã chốt: bỏ plan, đường nhanh intent + metric (§2) |
| [STATUS.md](STATUS.md) | Kết quả các run thật, cấu hình đang dùng, kiểm chứng đã có |
| [A10080_SETUP.md](A10080_SETUP.md) | Chạy trên Colab A100 40/80GB, lỗi đã gặp, file cần giữ |
| [analysis/](analysis/) | Phân tích từng run |

Run gần nhất: **40 đúng / 17 sai / 43 abstain, PA 0.23**, 2799 giây cho 100 câu trên A100 40GB ([phân tích](analysis/qwen100_20261103_025723_858118.md)).

## Chạy local (CPU/mock), từ root ZAIC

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

1. Upload toàn bộ `khoa/` lên `MyDrive/ZAIC/khoa`.
2. Chạy [prepare_assets.ipynb](prepare_assets.ipynb) **một lần trên CPU**: chuẩn bị wheels/lock trên `MyDrive/ZAIC_assets`.
3. Chạy [colab_run.ipynb](colab_run.ipynb) trên A100 40GB hoặc 80GB:
   - khôi phục venv từ Drive;
   - **tải model từ Hugging Face**;
   - precache, khởi động 2 server, smoke 3 câu, 100 câu, evaluate;
   - lưu debug và trả GPU.

Chi tiết và cấu hình ở [A10080_SETUP.md](A10080_SETUP.md).

## Mô hình và cấu hình

| | Coder | Verifier |
|---|---|---|
| Model | Qwen/Qwen3.5-9B (Apache-2.0) | Qwen/Qwen3.5-4B (Apache-2.0) |
| KV tuyệt đối | 6 GiB | 1.5 GiB |
| Footprint đo được | 25.62 GiB | 10.12 GiB |

- Tổng tham số hai checkpoint khoảng 14.31 tỉ, dưới trần 15B. Cần đối chiếu lại số tham số, giấy phép và ngày công bố trước khi nộp.
- BF16, thinking tắt, temperature 0, seed 0, text-only.
- 6 worker, prefill 2048, mỗi câu 300 giây, code budget 1 + 5.
- Máy chấm 2 × 32GB: mỗi model một card, mỗi model < 30.5 GiB.

## Docker

`predict.sh`:
- đọc `/data`, ghi `/result/submission.jsonl` và `/result/server_logs`; mỗi câu một log ở `/result/logs/`;
- khởi động model offline từ `/models`, mặc định 6 worker;
- trừ thời gian khởi động khỏi 6 giờ và chừa 120 giây cuối.

Chưa build/test image chứa weights, chưa kiểm thử trên 2 × 5090 (HANDOFF T6, đang hoãn trong giai đoạn public test).

`results/`, `server_logs/` và cache bị Git ignore. Muốn phân tích ở máy khác, gửi riêng `debug_bundle.zip`.
