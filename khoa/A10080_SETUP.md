# Chạy DataMate trên Colab (A100 40GB / 80GB)

> **Luồng hiện hành 2026-11-04:** `colab_run.ipynb` đã chuyển sang public eval **1000 câu trên A100 40 GB**, không còn chạy/evaluate samples100. Nó tạo đúng `SUBMIT_PUBLIC/submission.jsonl`, có resume, validator đủ 1000 ID, checksum, cleanup server và tự trả GPU. Đọc [PUBLIC_EVAL_COLAB.md](PUBLIC_EVAL_COLAB.md). A10080 không còn là mục tiêu của notebook này; profile `a10080` trong source vẫn được giữ cho môi trường khác.

Cập nhật 2026-11-03. Tên file giữ nguyên vì lý do lịch sử; notebook tự chọn profile theo VRAM: 40GB → `a10040`, 80GB → `a10080`. Run A100 gần nhất được lưu: [qwen100_20261103_075509_622101](analysis/qwen100_20261103_075509_622101.md) (52/1/47, PA 0.51, ~1286 giây). Run model mới nhất nói chung ở H200: 69/9/22, PA 0.60; không gán điểm/VRAM H200 cho Colab. Kế hoạch tiếp tục tại [HANDOFF.md](HANDOFF.md) và [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md); GPU config Colab giữ nguyên, P0–P3 chưa triển khai.

## 1. Cái gì nằm ở đâu

| Vị trí | Nội dung | Sau khi xoá runtime |
|---|---|---|
| `MyDrive/ZAIC/khoa` | Source, notebook, samples100, kết quả run | Giữ |
| `MyDrive/ZAIC/data_raw` | Dữ liệu gốc (không sửa) | Giữ |
| `MyDrive/ZAIC_assets/environments/<key>` | `wheels.tar`, `lock.txt`, `manifest.json` (thư viện) | Giữ |
| `MyDrive/ZAIC_assets/models/manifest.json` | (tuỳ chọn) revision model từng dùng, để ghim phiên bản | Giữ |
| `MyDrive/ZAIC_assets/compiled/<key>.tar` | Compile cache vLLM/Triton/Inductor | Giữ |
| `/content/zaic_runtime/<key>/env` | Project venv (cài từ wheels) | Mất |
| `/content/zaic_runtime/models/{coder,verifier}` | **Model tải từ Hugging Face** | Mất |
| `/content/datamate_data/train`, `/content/datamate_cache` | Bản copy dữ liệu, pickle precache/profile | Mất |

Model **không** còn lưu trên Drive: mỗi phiên GPU tải thẳng từ Hugging Face (nhanh hơn copy khoảng 27 GiB qua Drive FUSE). Thư mục `ZAIC_assets/models/` cũ có thể xoá, nên giữ `manifest.json` nếu muốn ghim revision.

## 2. Chuẩn bị một lần trên CPU: `prepare_assets.ipynb`

1. Upload toàn bộ `khoa/` (cả file chưa track) lên `MyDrive/ZAIC/khoa`.
2. Chọn runtime **CPU**, chỉnh `ROOT`, chạy hết các cell. Lệnh `setup_colab.py prepare` sẽ:
   - `pip download --only-binary` mọi wheel;
   - dựng venv thử bằng uv;
   - freeze ra `lock.txt`, đóng gói `wheels.tar`.
3. Log ở `ZAIC_assets/prepare.log`. Cell cuối flush Drive và ngắt runtime CPU.

Key môi trường = hash(Python major.minor, platform, machine, SOABI, **danh sách gói yêu cầu** sau khi bỏ comment/dòng trống/CRLF). Runtime CPU và GPU phải cùng Python/ABI. Nếu key đổi mà một môi trường cũ cùng Python/ABI có `lock.txt` thoả mọi yêu cầu, restore tự dùng lại môi trường đó. Không có thì báo lý do cho từng môi trường trên Drive.

`--with_models` khôi phục luồng cũ (lưu model lên Drive); mặc định không dùng.

## 3. Phiên GPU: `colab_run.ipynb`

1. Chọn A100 (40GB hoặc 80GB). Notebook đọc VRAM bằng nvidia-smi, cần ≥ 38000 MiB. High RAM là RAM hệ thống, không phải VRAM.
2. **Restore** (`setup_colab.py restore`):
   - giải nén wheels, cài venv bằng `uv pip install -r lock.txt` rồi `uv pip check` (khoảng 30 giây);
   - tải 2 model từ Hugging Face bằng `setup_colab.py fetch-model` (hf-xet, 16 luồng; in GiB, giây, MB/s). Ghim revision theo `ZAIC_assets/models/manifest.json` nếu có, không thì lấy bản mới nhất; revision dùng thật ghi vào `setup_state.json`;
   - chạy lại cell trong cùng runtime sẽ bỏ qua bước tải;
   - cần mạng tới huggingface.co; đặt `HF_TOKEN` nếu bị giới hạn.
3. Stage dữ liệu `public_test/data` vào SSD, chạy `precache.py` (mỗi business đọc/làm sạch 1 lần, ghi pickle).
4. **start_servers.py**: 2 server vLLM, monitor VRAM, warmup chat/schema thật.
5. Smoke 3 câu, rồi chạy 1000 câu public vào `working_submission.jsonl`; không đọc answers và không gọi `evaluate.py`.
6. Validator tạo `submission.jsonl` chỉ khi đủ đúng 1000 ID hợp lệ; copy file nộp sang `MyDrive/ZAIC/SUBMIT_PUBLIC/`.
7. Cell cuối: dừng server trong `finally`, lưu compile cache, export debug, flush Drive, `runtime.unassign()`.

Mọi lệnh dự án chạy bằng `PROJECT_PYTHON` (python của venv). Không cài GPU stack vào kernel Colab.

## 4. Cấu hình (nguồn: `runtime_profiles.py`)

| Tham số | a10040 (A100 40GB) | a10080 (A100 80GB) |
|---|---:|---:|
| Worker / inflight / max_num_seqs | 6 / 6 / 6 | 6 / 6 / 6 |
| Context / prefill coder, verifier | 32768 / 2048, 2048 | như trái |
| KV tuyệt đối coder / verifier | 6 / 1.5 GiB | 6 / 1.5 GiB |
| Layout | GPU0 cả hai (fraction kiểm tra .64/.33) | GPU0 cả hai (.55/.30) |
| Pool cap kiểm tra lúc khởi động | 26.5 / 13 GiB | 29 / 24 GiB |
| Startup / runtime reserve | 256 / 512 MiB | 1024 / 6144 MiB |
| Giới hạn mỗi model / tổng card | 30 / 39.5 GiB | 30 / 78 GiB |

Chung:

- BF16, text-only (`--language-model-only`), thinking **chỉ bật khi 9B sinh code và 4B verify** (temperature 0.6, top_p 0.95, top_k 20, seed 0; vLLM `--reasoning-parser qwen3`), các bước khác tắt thinking, temperature 0, prefix cache, chunked prefill. `--no_thinking` (start_servers.py và run.py) quay về chế độ cũ: thinking tắt, temperature 0.
- Mỗi câu 300 giây, mỗi execute 20 giây, tối đa 2 lần sinh code và 1 lần verify mỗi câu.

Launcher (`start_servers.py`):

- **KV cấp tuyệt đối** bằng `--kv-cache-memory-bytes`, nên bộ nhớ không phụ thuộc kích thước card. vLLM thiếu flag này thì dừng, trừ khi truyền `--allow_fraction_fallback`.
- Ước lượng trước khi chạy (dung lượng safetensors + KV + 2.5 GiB). Sau khi server sẵn sàng thì đo footprint thật từ log vLLM, hoặc chênh lệch nvidia-smi nếu log không in. Ghi `footprint`, `fits_single_gpu` vào `server_logs/*.config.json`, tổng chung card vào `colocated_footprint.json`. Một model vượt 30 GiB thì dừng.
- Môi trường server: `PATH` có `venv/bin` (để vLLM/FlashInfer thấy `ninja`), `VLLM_USE_FLASHINFER_SAMPLER=0` (greedy không cần sampler FlashInfer, tránh biên dịch JIT).
- Monitor NVML (`monitor_vram.py`) lấy mẫu 1 giây, ngưỡng 30 GiB cho mỗi model. Đây là guard, không phải phân vùng cứng.

Đo thật run025723: 9B 25.62 GiB, 4B 10.12 GiB, tổng 35.74 GiB. Nếu 4B OOM khi khởi động trên 40GB, thêm `--coder_kv_gib 5`.

## 5. Máy chấm 2 × 32GB

Thấy 2 GPU thì launcher đặt 9B lên GPU0 và 4B lên GPU1 (profile `conservative`, cùng KV/prefill/worker). Mỗi model đã đo < 30 GiB nên vừa một card 32GB. Vẫn cần kiểm thử thật trên phần cứng đích (HANDOFF T6).

## 6. Lỗi đã gặp và cách xử lý (đã sửa trong source)

| Triệu chứng | Nguyên nhân | Sửa |
|---|---|---|
| `environments/<key>/manifest.json missing` | Chưa prepare, hoặc key đổi vì requirements khác byte (CRLF/comment) | Key theo danh sách gói; tự dùng lại môi trường tương thích; thông báo lý do |
| `No module named pip` ở bước kiểm tra | venv tạo bằng uv không có pip; `lock.txt` (pip freeze) không chứa pip | `uv pip check` |
| Cell restore chạy lâu, không in gì | Copy khoảng 27 GiB model từ Drive | Tải model từ Hugging Face, có in tiến độ |
| `No such file or directory: 'ninja'` khi khởi động 9B | Gọi python venv mà không activate, `venv/bin` không trong PATH; FlashInfer biên dịch JIT sampler | Thêm `venv/bin` vào PATH, tắt sampler FlashInfer |
| Cảnh báo colocated estimate > 39.0 GiB | Ước lượng tính cả vision encoder không nạp | Ngưỡng a10040 = 39.5 GiB; số thật xem `colocated_footprint.json` |

## 7. File cần giữ sau mỗi run (`khoa/results/qwen100_<timestamp>/`)

| File | Dùng để |
|---|---|
| `notebook_config.json`, `setup_state.json` | Profile, project Python, revision model, thời gian setup (`models_ready_seconds`) |
| `server_logs/*.config.json`, `colocated_footprint.json` | Lệnh launcher, KV, footprint thật |
| `server_logs/coder.log`, `verifier.log`, `gpu_memory.jsonl`, `warmup.json` | Khởi động, OOM, warmup |
| `server_logs/model_vram*.json*`, `vram_limit_failure.json` | Số đo VRAM theo process |
| `submission.jsonl`, `report.json`, `run_status.json` | Kết quả, PA, wall time |
| `logs/<id>.json`, `system_prompt.txt` | Context, code, output, review, token, finish_reason từng câu |
| `debug_summary.json`, `debug_bundle.zip` | Tổng hợp latency/token; gói để chuyển về local |

`results/` bị Git ignore; gửi riêng `debug_bundle.zip` khi cần phân tích ở máy khác.

## 8. Trả GPU

Run all thành công thì cell cuối tự ngắt runtime. Nếu một cell lỗi, Run all dừng trước cell cuối: sau khi lấy log, chạy cell cuối hoặc dùng "Disconnect and delete runtime" để không tốn compute units.
