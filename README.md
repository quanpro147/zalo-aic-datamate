# DataMate — đội FITHCMUS-6 (Zalo AI Challenge 2026)

Agent trả lời câu hỏi tiếng Việt trên dữ liệu bảng (CSV, Excel, SQLite) của doanh nghiệp nhỏ, chạy hoàn toàn offline. Agent trả về một đáp án có kiểu, hoặc bỏ qua khi chưa đủ căn cứ.

| Tập | PA | Ghi chú |
|---|---:|---|
| Public (1.000 câu) | **0.642** | hạng 324; 740 đúng, 98 sai, 162 bỏ qua |
| Private, nộp 28/11/2026 (500 câu) | **−0.026** | sai nhiều hơn đúng; giải pháp chưa tổng quát tốt sang loại hình doanh nghiệp mới |
| Private, nộp 20/11/2026 (500 câu) | −0.164 | |

Bảng kết quả và ablation: [docs/RESULTS.md](docs/RESULTS.md). Thể lệ cuộc thi: [docs/COMPETITION.md](docs/COMPETITION.md).

## 1. Cách hoạt động

```text
/data ─► nạp + chuẩn hoá bảng ─► đường nhanh: luật và 9B cùng đọc ra intent
                                    │ khớp nhau và có hàm tính sẵn ──────────► đáp án
                                    ▼ còn lại
                                 9B viết 3 chương trình (pandas, SQL, decomposition), chạy sandbox, sửa tối đa 2 lần
                                    │ ≥ 2 chương trình khác loại đồng ý ─────► đáp án
                                    ▼ còn lại: bỏ qua
                                 4B chấm từng ứng viên; chỉ thay "bỏ qua" khi P(Yes) ≥ 0.95
```

| Mô hình | Revision | Tham số | Vai trò |
|---|---|---:|---|
| [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) + LoRA r=16 | `c202236235762e1c871ad0ccb60c8ee5ba337b9a` | 9,653 tỷ | Đọc intent, viết và sửa code |
| [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B) + LoRA r=16 | `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` | 4,660 tỷ | Chấm ứng viên của các câu bị bỏ qua |

Tổng 14,31 tỷ tham số, dưới giới hạn 15 tỷ. Cả hai có giấy phép Apache-2.0.

## 2. Cấu trúc thư mục

```text
├── Dockerfile               image suy luận
├── requirements.txt         thư viện suy luận (đã cố định phiên bản)
├── requirements-train.txt   thư viện huấn luyện (môi trường riêng)
├── requirements-dev.txt     thư viện chạy test
├── scripts/                 smoke test, cài gói còn thiếu cho image
├── docs/                    thể lệ, kết quả, ghi chú các lần nộp thử
├── report/                  mã nguồn LaTeX của báo cáo
├── training/                manifest, hash và chương trình mẫu (không có dữ liệu)
└── khoa/
    ├── datamate/            agent: nạp dữ liệu, intent, hàm tính, sandbox, bỏ phiếu
    ├── run.py               chạy agent trên một split
    ├── start_servers.py     bật vLLM
    ├── evaluate.py          chấm PA theo luật cuộc thi
    ├── selector4b.py        verifier 4B: train, score, merge
    ├── train_lora_a100.py   huấn luyện LoRA cho 9B
    ├── docker/              predict.sh, pipeline.py
    ├── tools/               tạo dữ liệu, gộp adapter, phân tích
    └── tests/               unit test
```

Các file `.md` khác trong `khoa/` là nhật ký phát triển, có thể ghi số liệu cũ.

## 3. Yêu cầu phần cứng và môi trường

| Việc | Phần cứng | Môi trường |
|---|---|---|
| Test, tiền xử lý | CPU | Python 3.12, `requirements-dev.txt` |
| Suy luận | 2 × RTX 5090 32 GB, hoặc 1 × A100 40 GB | Docker + NVIDIA Container Toolkit, CUDA ≥ 12.8 |
| Train LoRA 9B | A100 80 GB hoặc RTX PRO 6000 96 GB | Python 3.13, `requirements-train.txt` |
| Train verifier 4B | L4 24 GB | như trên |

Thời gian đo được: 1.000 câu public mất khoảng 4 giờ trên một A100 40 GB (4 worker).

### Kiểm tra nhanh, không cần GPU, dữ liệu hay trọng số

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/smoke_test.py         # dữ liệu tổng hợp + mô hình giả, kiểm tra luồng chạy
python -m pytest khoa/tests -q
```

Các test cần dữ liệu cuộc thi sẽ tự bỏ qua trên bản clone mới.

Đã chạy thử ngày 26/12/2026 trên một RTX PRO 6000 96 GB, từ bản clone sạch: cài đặt, tải và gộp adapter theo mục 4, xếp file như trong `Dockerfile`, rồi chạy `khoa/docker/predict.sh` ngoài Docker với 6 câu public, đủ cả bước 9B và 4B. Một lượt 30 câu public trước đó mất 20 phút cho bước 9B. Đáp án có thể khác một phần giữa các lần chạy (xem mục hạn chế trong báo cáo). Chưa thử `docker build`.

## 4. Đặt dữ liệu và trọng số

Dữ liệu cuộc thi không có trong repo. Tải từ trang Zalo AI Challenge rồi đặt như sau:

```text
data_raw/train/        questions.jsonl  answers.jsonl  rulebook.md  calendar.csv  data/<business_id>/
data_raw/public_test/  questions.jsonl  rulebook.md    calendar.csv               data/<business_id>/
```

Trọng số (không có trong repo):

| Thành phần | Link |
|---|---|
| Adapter LoRA 9B `c0414` | [`round4/checkpoint-0414`](https://huggingface.co/quanpro147/datamate-fithcmus-6-lora/tree/main/round4/checkpoint-0414) |
| Adapter LoRA verifier 4B | [`verifier/adapter_final`](https://huggingface.co/quanpro147/datamate-fithcmus-6-lora/tree/main/verifier/adapter_final) |
| Docker image | Không công khai vì image chứa dữ liệu train của cuộc thi. Tự build theo mục 5 |

Tải adapter và mô hình gốc, rồi gộp:

```bash
pip install huggingface_hub==2.8.0   # cung cấp lệnh hf
hf download quanpro147/datamate-fithcmus-6-lora --local-dir weights
hf download Qwen/Qwen3.5-9B --revision c202236235762e1c871ad0ccb60c8ee5ba337b9a --local-dir weights/base_9b
hf download Qwen/Qwen3.5-4B --revision 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a --local-dir weights/base_4b

# Gộp cần GPU ≥ 24 GB và môi trường train (Python 3.13)
pip install -r requirements-train.txt
mkdir -p models
# weights/round4/ gồm train_config.json và checkpoint-0414/
python khoa/tools/merge_pilot_lora.py --training_run weights/round4 --adapter_subdir checkpoint-0414 \
    --base_model weights/base_9b --output models/qwen35_9b_datamate --receipt weights/merge_9b.json
python khoa/tools/merge_verifier_4b.py --base_model weights/base_4b \
    --adapter weights/verifier/adapter_final --output models/qwen35_4b_verifier_merged
```

## 5. Suy luận

### Bằng Docker

```bash
docker build -t datamate:final .
docker run --rm --gpus all --network none --ipc=host \
    -v "$PWD/data_raw/public_test:/data:ro" -v "$PWD/result:/result" datamate:final
```

Máy chỉ có một GPU thì thêm `-e DATAMATE_SINGLE_GPU=1`. Thiếu biến này, bước 4B không tìm thấy GPU thứ hai nên bị bỏ qua, kết quả chỉ còn của 9B. Thêm `-e DATAMATE_LIMIT=5` để chạy thử 5 câu đầu.

Kết quả nằm ở `result/submission.jsonl`, log từng câu ở `result/logs/<id>.json`. Image nộp cho BTC được ghép bằng `khoa/colab_build_docker.ipynb` (không cần Docker daemon) từ cùng base image và mã nguồn.

### Không dùng Docker (một GPU, chỉ 9B)

```bash
pip install vllm==0.33.0 accelerate==1.15.0   # Python 3.12; bước 4B cần accelerate, image Docker đã có sẵn
python scripts/install_missing.py requirements.txt --target pylib   # chỉ cài gói vLLM chưa có
export PYTHONPATH="$PWD/pylib"
cd khoa
python precache.py --data_dir ../data_raw/public_test/data --workers 4 --report --execution_check
python colab_public_workflow.py --split_dir ../data_raw/public_test --data_dir ../data_raw/public_test/data \
    --run_dir results/public_run --coder_model ../models/qwen35_9b_datamate \
    --profile conservative --lora_eval_profile --workers 4 --expected_questions 1000 \
    --time_budget 360 --max_retries 2 --repair_policy fallback --fast_disagree code \
    --code_vote --code_vote_k 3 --code_vote_min 2 --code_vote_zero_min 3 --code_vote_strategy chase \
    --code_vote_min_families 2 --code_vote_repair_cap 90 --no_verifier
```

Bước 4B nằm trong `stage_4b` của [khoa/docker/pipeline.py](khoa/docker/pipeline.py).

### Chấm điểm

```bash
python khoa/evaluate.py --answers training/splits_v1/validation/answers.jsonl \
    --questions training/splits_v1/validation/questions.jsonl --predictions <run>/submission.jsonl
```

## 6. Dựng lại huấn luyện

**Bước 1 — chia dữ liệu và tiền xử lý.** Chia 30 doanh nghiệp thành 18 train, 6 validation, 6 test:

```bash
python khoa/tools/build_business_splits.py --source data_raw/train --data_dir data_raw/train/data --out training/splits_v1
python khoa/precache.py --data_dir data_raw/train/data --workers 4 --report
```

**Bước 2 — sinh dữ liệu.** Mô hình viết chương trình cho câu hỏi train. Chỉ giữ chương trình cho kết quả khớp đáp án và chạy lại vẫn đúng. Quy trình: [khoa/COLLECT1319_GUIDE.md](khoa/COLLECT1319_GUIDE.md). Các script chính trong `khoa/tools/`: `build_pilot_training_records.py`, `replay_pilot_training_records.py`, `collect1319_postprocess.py`, `build_continuation_sft.py`, `build_round4_*.py`.

**Bước 3 — train LoRA 9B.** Sáu vòng, mỗi vòng khởi tạo từ adapter của vòng trước:

| Vòng | Mẫu | Bước | Learning rate | Adapter |
|---|---:|---:|---:|---|
| 1. Pilot | 462 | 29 | 5e-5 | v1 |
| 2. Train residual | 3.989 | 250 | 2e-5 | v2 |
| 3. Bổ sung test nội bộ | 1.618 | 102 | 1e-5 | cont102 |
| 4. Chương trình mẫu viết bằng Codex | 296 | 19 | 2e-5 | c0019 |
| 5. Chương trình mẫu viết bằng Claude | 326 | 21 | 2e-5 | c0021 |
| 6. Phủ đủ 3.000 câu (vòng "round 4") | 6.610 | 414 | 2e-5 | **c0414** |

```bash
python khoa/train_lora_a100.py --data <sft.jsonl> --output runs/<tên> \
    --model Qwen/Qwen3.5-9B --revision c202236235762e1c871ad0ccb60c8ee5ba337b9a \
    --mode auto --rank 16 --epochs 1 --grad_accum 16 --learning_rate 2e-5 --max_length 32768 \
    --save_steps 10 --require_fast_kernels --init_adapter runs/<vòng trước>/adapter_final
```

Vòng 1 bỏ `--init_adapter`. Hash của từng bộ dữ liệu nằm trong `training/**/manifest.json`.

**Bước 4 — train verifier 4B:**

```bash
python khoa/selector4b.py train --data <selector_train.jsonl> --model weights/base_4b --output runs/verifier \
    --epochs 2 --lr 1e-4 --rank 16 --grad_accum 16
```

Kernel CUDA không tất định từng bit, nên train lại cho trọng số gần giống chứ không trùng khớp.

## 7. Dữ liệu và tính tuân thủ

- Chỉ dùng tập train của BTC và dữ liệu sinh ra từ đó. Không câu public nào nằm trong dữ liệu train của adapter cuối.
- Một run thử nghiệm từng train trên 94 câu public. Nhóm đã loại run đó, xem [docs/RESULTS.md](docs/RESULTS.md#run-bị-loại).
- Không có logic theo ID câu hỏi hoặc doanh nghiệp, không đọc đáp án khi suy luận.
- Repo không chứa dữ liệu cuộc thi, trọng số hay khoá bí mật.
