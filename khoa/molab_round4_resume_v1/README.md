# Resume Round 4 trên molab

Mục tiêu đầu tiên là benchmark đúng 10 optimizer steps, không chuyển toàn bộ run
ngay lập tức. Molab có phiên tối đa 12 giờ, nên sau benchmark mới chọn độ dài segment.

## Trước khi chạy

1. Đợi Colab lưu checkpoint bội số 10 gần nhất, ví dụ `checkpoint-0040`, rồi dừng.
2. Kiểm tra checkpoint có đủ `checkpoint_state.json`, `optimizer_state.pt`,
   `adapter_model.safetensors` và `adapter_config.json` trên Drive.
3. Giữ nguyên `ZAIC/khoa/lora_v2_train` và parent run c0021 trên Drive.
4. Upload **folder nhỏ này** vào file browser của molab. Không cần upload model 9B
   hay dataset 160 MB bằng trình duyệt; notebook tải chúng trực tiếp từ Drive.

## Chạy probe

1. Mở `molab_round4_resume.py` trong molab và gắn RTX Pro 6000 Blackwell 96 GB.
   Chạy ô kết nối Drive. Ô này dùng `use_local_webserver=False`, vì vậy nó sẽ in
   URL xác thực thay vì cố mở browser trong container. Mở URL đó trên máy của
   bạn, đăng nhập và dán authorization code vào prompt của ô. Token được cache
   trong file `.env` riêng của notebook để có thể kết nối lại sau khi sandbox
   được tạo mới. Không chia sẻ nội dung `.env` hoặc authorization code.
2. Notebook đã điền sẵn run hiện tại `lora_v2_a100_20261114_071730_113063`.
3. Giữ `checkpoint-0040`, run mới `round4_molab_probe_20261114_0040_to_0050`
   và stop step `50` cho lần probe đầu.
   Giữ `drive_root=.`; filesystem đã trỏ thẳng vào ZAIC đúng bằng folder ID
   `1ApQAnJ772i6ZcjD2LG-uXO82OotaiYKO`. My Drive có hai mục trùng tên ZAIC:
   folder thường chỉ chứa docker_bundle, còn shortcut trỏ tới dữ liệu train.
   Dùng ID tránh `MultipleFilesError` mà không cần đổi tên hoặc xóa mục nào.
   Nếu không tìm thấy package, script mới in các thư mục ở đầu Drive để kiểm tra
   tài khoản và đường dẫn thực tế. Drive phải có
   `ZAIC/khoa/lora_v2_train/DATA_MANIFEST.json`. Nếu chỉ thấy Drive trống hoặc
   không có ZAIC, kiểm tra đã đăng nhập đúng tài khoản chứa dữ liệu hay chưa.
4. Sau khi ô Drive trả về thành công và biến `fs` xuất hiện, bấm
   **Run portable resume probe**.
5. Khi checkpoint 0050 được ghi xong, nó được upload ngay về
   `ZAIC/khoa/results/<molab_run>/checkpoint-0050`.

Probe kiểm tra SHA dataset, hash parent adapter, kernel CUDA forward/backward và
optimizer/scheduler state trước khi học tiếp. Khác biệt GPU/path/version được ghi
trong `portable_resume_audit.json`; mọi hyperparameter và hash dữ liệu vẫn strict.

Sau probe, so thời gian 10 step với Colab. Nếu ổn, chạy lại từ checkpoint mới và
đặt stop step cao hơn (nên từng segment 50–100 step để không vượt phiên 12 giờ).

## Sửa 14/11 (v10): bỏ hẳn build CUDA

Sandbox bị terminate đúng lúc build `causal-conv1d` từ source (torch 2.11 + CUDA 13
không có wheel dựng sẵn). Bản v10 không compile gì nữa:

- `requirements-train.txt` pin `torch==2.10.0` (PyPI, CUDA 12.8, có sm_120 cho Blackwell).
- `run_molab_resume.py` tạo venv **riêng, không `--system-site-packages`** (`/tmp/zaic_molab/env_torch210`),
  để torch 2.11/torchvision của image molab không lẫn vào.
- `install_kernels_molab.py` tải wheel chính thức `causal_conv1d-1.7.0+cu12torch2.10cxx11abiTRUE-cp313-...whl`
  từ GitHub release v1.7.0, kiểm SHA-256 theo digest của release, cài `--no-deps`, rồi chạy thử
  forward/backward CUDA ngay (lỗi kiến trúc GPU sẽ dừng trước khi tải 9B).
- Trainer, dataset, hyper-param và kiểm tra resume giữ nguyên; khác version torch được ghi vào
  `portable_resume_audit.json` như các khác biệt GPU/path khác.

Các mục "Sửa build CUDA trên MoLab" bên dưới là lịch sử, không còn áp dụng.

## Trạng thái kiểm tra trực tiếp

Ngày 2026-11-14, marimo Pair đã xác nhận dataset manifest, checkpoint-0040 và
parent checkpoint-0021 đều có trong folder ID trên. Chưa xác nhận probe đã train
thành công. Khi endpoint báo `sandbox terminated`, cần mở lại notebook trên
MoLab và lấy URL Pair mới để kết nối; URL cũ không còn dùng được.

## Sửa build CUDA trên MoLab

Build đã lỗi do thiếu `nv/target`, sau đó thiếu CUB, rồi phát hiện compiler
CUDA 13.3 không đồng bộ với runtime/header 13.0 của PyTorch. Installer mới đưa
venv/bin vào PATH cho ninja và cài riêng nvcc/crt/nvvm 13.0.88, runtime 13.0.96,
CCCL 13.0.85 trong venv. CUDA_HOME và các include path trỏ vào toolkit riêng.
PyTorch và các thư viện train vẫn được giữ phiên bản.

Đã kiểm tra cú pháp bản sửa. Phiên remote tắt trước khi kiểm chứng build với
toolkit đồng bộ này; chưa có checkpoint-0050, chưa kết luận hiệu năng MoLab.
Nếu phiên còn giữ `/tmp/zaic_molab` sau lỗi setup và kernels đã sửa thành công,
driver hỗ trợ `--reuse_local`: kiểm tra hash checkpoint rồi dùng lại downloads
và venv. Khi sandbox tạo mới, chạy bình thường để tải lại assets.

Phiên tiếp theo cũng bị terminate trong lúc build, không có traceback compiler
cuối. Chưa xác định chắc nguyên nhân terminate. Để giảm RAM/CPU, installer hiện
build causal-conv1d 1.7.0 từ sdist đã kiểm SHA256, chỉ cho compute capability
của GPU hiện tại (RTX Pro 6000: sm_120), MAX_JOBS=1 và NVCC threads=1. Chỉ patch
cấu hình build trong setup.py; mã kernel toán học giữ nguyên. Đã kiểm thử patch
với setup.py upstream v1.7.0 và kiểm tra cú pháp; chưa xác nhận build GPU xong.

Khi điều khiển qua Pair, dùng enqueue_command để chạy cell dài theo lịch của
notebook. Ghi log/status ra file và theo dõi qua Files API; tránh gửi scratchpad
request giữa lúc kernel đang chạy, vì request hết hạn có thể dẫn tới ngắt cell.

## Sửa 15/11 (v11): môi trường kernel marimo rò vào venv train

Sandbox mới export `PYTHONSAFEPATH=1` (Python bỏ thư mục chứa script khỏi
`sys.path` → `ModuleNotFoundError: train_kernels`) cùng `PYTHONPATH`,
`LD_LIBRARY_PATH`, `CUDA_HOME` của stack CUDA 13. `run_molab_resume.main` giờ xoá
4 biến này trước khi tạo venv/chạy trainer. Chạy nền bằng
`launch_background.py` (detached, `start_new_session`) để không phụ thuộc Pair.
Training round 4 chạy tiếp từ `round4_molab_20261114_from0040/checkpoint-0160`
vào run `round4_molab_20261115_from0160` (≈72–80 s/step).
