# Gửi bạn chạy sinh dữ liệu trên server A100 40 GB

Gói này chứa code, toàn bộ split 1.319 câu và khoảng 185 MB database train cần cho inference. Gói **không chứa** model Qwen3.5-9B và adapter v1 vì hai phần đó phải lấy riêng từ Hugging Face/Drive.

Thư mục này trong Git chỉ là template nhẹ. Tạo lại bundle và ZIP bằng:

```bash
python khoa/tools/build_ssh_collect_bundle.py --out khoa/generated_collect1319_ssh
python khoa/tools/finalize_ssh_collect_bundle.py \
  --bundle khoa/generated_collect1319_ssh \
  --zip khoa/collect1319_ssh_a10040_ready.zip
```

`generated_collect1319_ssh/` và ZIP là artifact cục bộ, không commit lên GitHub.

## Bạn cần gửi cho người chạy

1. File ZIP này.
2. Folder training run của adapter v1, tối thiểu phải có:
   - `train_config.json`
   - `train_status.json`
   - `adapter_final/adapter_config.json`
   - `adapter_final/*.safetensors` và tokenizer đi kèm
3. Hugging Face token chỉ khi server cần token để tải model. Không gửi token trong ZIP hoặc ghi vào log.

Server cần Ubuntu/Linux, một A100 40 GB đang trống, NVIDIA driver hoạt động, Python 3.10-3.13, Internet khi cài package/tải model và khoảng 70 GB SSD trống. Nên chạy trong `tmux` vì toàn bộ 25 chunk có thể kéo dài nhiều giờ.

## Lệnh gửi nguyên văn cho người chạy

```bash
unzip collect1319_ssh_a10040_ready.zip
cd collect1319_ssh_a10040_ready

# 1) Cài hai môi trường tách biệt: inference và merge adapter.
bash setup_server.sh

# 2) Đặt folder adapter v1 đã nhận, ví dụ ở /data/adapter_v1_run.
# Tải đúng revision base đã ghi trong train_config.json.
bash download_base_model.sh /data/adapter_v1_run /data/qwen35_9b_pinned

# 3) Chạy trong tmux. Database đã có sẵn trong ZIP.
tmux new -s collect1319
BASE_MODEL=/data/qwen35_9b_pinned \
ADAPTER_RUN=/data/adapter_v1_run \
RUN_NAME=collect1319_a10040_v1 \
bash run_collection_a10040.sh 2>&1 | tee work/collection_console.log
```

Tách khỏi `tmux` bằng `Ctrl-b`, rồi nhấn `d`. Xem lại bằng:

```bash
tmux attach -t collect1319
```

Nếu SSH/server ngắt, chạy lại đúng lệnh ở bước 3 với cùng `RUN_NAME=collect1319_a10040_v1`. Script kiểm hash model, code và database, bỏ qua chunk đã xong và tiếp tục câu còn thiếu. Không đổi code, adapter, model, database hoặc `CHUNK_BUDGET_SECONDS` giữa các lần resume.

Tiến độ sẽ có dạng `[x/1019] code collection`, `[x/1319] intent collection` và `[chunk/25]`. Hoàn thành khi file `work/results/collect1319_a10040_v1/collection_status.json` có `"status": "completed"`.

## Đóng gói kết quả gửi lại

Sau khi completed:

```bash
RUN_NAME=collect1319_a10040_v1 bash pack_result.sh
sha256sum -c collect1319_a10040_v1_RESULT.zip.sha256
```

Gửi lại hai file:

- `collect1319_a10040_v1_RESULT.zip`
- `collect1319_a10040_v1_RESULT.zip.sha256`

Không cần gửi `.venv-*`, base model, merged model, cache hoặc toàn bộ folder `work`. File kết quả chứa log từng câu, snapshot, receipt model và trạng thái cần thiết để hậu xử lý thành dữ liệu train.

## Khi có lỗi

- Lỗi cài đặt: gửi `python3 --version`, `nvidia-smi` và đoạn cuối màn hình `setup_server.sh`.
- Lỗi model: kiểm tra adapter có đủ `train_config.json`, `train_status.json`, `adapter_final/*.safetensors`; dùng lại `download_base_model.sh` để bảo đảm đúng revision.
- OOM hoặc server model không lên: gửi `work/results/collect1319_a10040_v1/start_servers.log` và `server_logs/coder.log`.
- Lỗi một chunk: gửi `collection_console.log`, `collection_status.json` và `chunks/<chunk>/inference.log`; sau đó có thể chạy lại cùng lệnh để resume.

Gold train nằm trong gói để hậu xử lý sau cùng nhưng workflow inference không đưa `answers.jsonl` vào prompt. Chỉ dùng kết quả khi trạng thái toàn bộ collection là `completed`.
