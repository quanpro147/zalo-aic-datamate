# Bàn giao Claude: tiếp tục Round 4 từ Colab, xử lý MoLab

Cập nhật cuối: 14/11/2026, Asia/Bangkok. Workspace: `D:/viettle-sql-agent`.
Tài liệu này là đầu vào cho việc tiếp quản MoLab; đọc cùng
[HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md) cho dữ liệu, điểm public,
policy và các ràng buộc dự án. Các hướng dẫn ngày 07–10/11 là lịch sử.

## 1. Kết luận hiện tại — không được nhầm

- Người dùng đã train Round 4 trên Colab, dừng sau khi lưu **checkpoint-0040**.
- Muốn dùng MoLab để tiếp tục, giảm compute unit Colab. Probe chỉ chạy **40 → 50**,
  chưa cho chạy toàn bộ tới step 414 trên MoLab.
- **Chưa xác nhận có bất kỳ optimizer step mới nào trên MoLab. Chưa có bằng chứng
  checkpoint-0050 hoặc adapter_final của Round 4 đã được tạo.**
- Đã sửa OAuth/Drive và một số lỗi CUDA. Nhưng sandbox vẫn bị nền tảng chấm dứt
  trong lúc build, kể cả bản nhẹ nhất. Không được báo “đã fix xong pipeline”.
- URL Pair gần nhất `https://sb-f89c5865a5bef709.sb.molab.run` đã trả
  **HTTP 410: sandbox terminated**. Nó không còn dùng được; cần URL mới nếu tiếp tục.
- Không xóa/ghi đè checkpoint Colab gốc. Folder probe là run riêng.

## 2. Checkpoint và dữ liệu chính xác

| Mục | Giá trị |
|---|---|
| Run Colab đang train | `lora_v2_a100_20261114_071730_113063` |
| Resume source | `checkpoint-0040` |
| Probe destination | `round4_molab_probe_20261114_0040_to_0050` |
| Probe stop | 50 |
| Full training | 414 optimizer steps, 1 epoch |
| Dataset | 6.610 records / 2.692 sources |
| Dataset SHA256 | `934beebdb18cc55c7d19fd50a7856234514851c6a3751c5d04b79540bf526944` |
| Base | `Qwen/Qwen3.5-9B` |
| Revision | `c202236235762e1c871ad0ccb60c8ee5ba337b9a` |
| Parent trước Round 4 | `lora_v2_a100_20261112_144332_752036/checkpoint-0021` |
| Mode | BF16 LoRA, rank 16, LR 2e-5, grad_accum 16, max_length 32768 |
| Seed / save_steps | 20261108 / 10 |

Trên Drive: `ZAIC/khoa/lora_v2_train` là package dữ liệu và code;
`ZAIC/khoa/results/<run>` là các checkpoint/log.

**Phân biệt:** resume Round 4 tại 0040 phải khôi phục adapter + optimizer/scheduler
và vị trí dữ liệu. Không warm-start lại từ c0021 hoặc 0040 với optimizer mới rồi
gọi đó là resume. `--init_adapter c0021` vẫn được trainer dùng để xác minh parent;
`--resume .../checkpoint-0040` mới là trạng thái học đang tiếp tục.

Checkpoint state đã đọc trực tiếp: global_step=40, next_epoch=0, next_batch=40.
Trainer gốc SHA256 được portable-resume cho phép:
`b1c0a777f1f14f215ff99f0272033e07dd77919000fb685fb078a27ff0678e2d`.

## 3. Điểm public và quy tắc tiếp tục dự án

Mốc được HANDOFF_ROUND4 ghi nhận tốt nhất: **c0021 + selector4B@0.95 = PA 0.636**.
Thông tin 0.621 trong hội thoại cũ đã được mốc này thay thế. Chỉ thay adapter sản
phẩm nếu eval theo cùng policy vượt release gate **>0.636**; không suy từ train loss.
Chưa được tự nộp bài, thay policy, đổi dữ liệu hoặc push GitHub.

Dataset Round 4 đã bao phủ 3.000/3.000 provided-train sources theo lineage;
validation631/test554 đã chuyển thành nguồn train, không còn là holdout sạch.
Public/private vẫn bị chặn khỏi training. Giữ các guard trong handoff Round 4.

## 4. Các file cần đọc và vai trò

Folder triển khai: `khoa/molab_round4_resume_v1/`.

| File | Vai trò / trạng thái |
|---|---|
| `molab_round4_resume.py` | Notebook marimo local: OAuth cache + root ID + preflight + UI probe |
| `run_molab_resume.py` | Tải artifacts, tạo venv, unpack/hash, train, upload checkpoint; có `--reuse_local` |
| `install_kernels_molab.py` | Toolkit CUDA 13.0 riêng và build causal-conv1d cho GPU hiện tại, 1 job/1 thread |
| `train_lora_molab.py` | Trainer portable resume, audit khác biệt môi trường, stop_after_step |
| `train_kernels.py` | Preflight kiểm kernel và CUDA forward/backward |
| `monitor_resources.py` | Ghi RAM và đồng bộ diagnostics mỗi 30 s bằng Drive client riêng |
| `MOLAB_FAILURE_REPORT_20261114.md` | Bằng chứng lỗi và hạn chế phép đo |
| `MANIFEST.json` | Hash/size snapshot local; không chứng minh GPU chạy thành công |

**Local và notebook live không hoàn toàn giống nhau.** Các phiên live đã có cell
`install_updated_support` chứa snapshot source helpers; thay helper trên máy local
không tự cập nhật snapshot này. Phiên live mới nhất có thêm resource-monitor wrapper;
notebook local chưa được ghép wrapper đó thành mặc định. Nếu dùng lại live notebook,
phải đọc cell hiện hành và thay snapshot support bằng source local mới, tránh cell
cũ ghi đè installer đã sửa. Cell `repair_cuda_kernels` cũ đã được disable khi chạy
probe đầy đủ; không Run all mù khiến cả hai luồng setup/train chạy trùng.

## 5. OAuth và lỗi hai mục ZAIC

My Drive của tài khoản đang dùng có hai mục cùng tên `ZAIC`:

- Folder thường ID `1gSjXqSdsG4xPeEFdKeUVWey8MKVH3C4M`: chỉ có `khoa/docker_bundle`.
- Shortcut ID `1c4XnBMpGWkwVFstgb3yilS2-lwy6a18F`, target folder đúng:
  **`1ApQAnJ772i6ZcjD2LG-uXO82OotaiYKO`**.

Đã kiểm tra folder target có đủ DATA_MANIFEST, checkpoint-0040 và parent c0021.
`fs.exists("ZAIC/...")` từng trả false khi thư viện gặp MultipleFilesError;
không diễn giải thành tài khoản không có dữ liệu.

Tạo filesystem với `root_file_id=<target ở trên>`, `token="cache"`,
`auth_kwargs={"use_local_webserver": False, "credentials_cache": ...}`.
Vì fs đã ở trong ZAIC, **drive_root = `.`**. Không thêm ZAIC lần nữa.

OAuth mặc định mở browser bên trong container gây `could not locate runnable browser`.
Headless flow đã chạy được: URL Google → người dùng nhập code ngay trong notebook.
Cache dùng `.env` với khóa `ZAIC_GDRIVE_OAUTH_B64`; đã quan sát cache còn sau reconnect.
Đây là credential thật được base64 hóa, **không phải mã hóa**. Không in/read ra chat,
commit hoặc đóng gói `.env`. Các phiên mới gần nhất không cần đăng nhập lại.

## 6. Lịch sử lỗi CUDA và bản sửa cuối

1. Không có wheel causal-conv1d khớp Python3.13/Torch2.11/CUDA13 → rơi vào source build.
2. Thiếu `nv/target` → thêm CCCL.
3. Thiếu `cub/block/block_load.cuh` → thêm include/cccl.
4. Compiler 13.3 nhưng runtime/header 13.0 → CCCL báo compiler/toolkit incompatible.
5. Bản sửa hiện cài private nvcc/crt/nvvm **13.0.88**, runtime **13.0.96**,
   CCCL **13.0.85**, trỏ CUDA_HOME/PATH/include vào venv. Không thay Torch/Triton.
6. Setup upstream causal-conv1d hardcode nhiều kiến trúc, bỏ qua TORCH_CUDA_ARCH_LIST.
   Installer hiện tải sdist 1.7.0, kiểm SHA từ PyPI, patch duy nhất setup flags:
   GPU hiện tại **sm_120**, **MAX_JOBS=1**, **NVCC threads=1**. Mã kernel giữ nguyên.

Đã test patch với setup.py upstream v1.7.0 và py_compile. **Chưa build xong GPU.**
Lượt cuối tạo `causal_conv1d.o` 16.788.120 bytes và file dependency CUDA backward,
sau đó toàn bộ endpoint trả 410. Không có traceback compiler cuối.

MoLab image quan sát: Torch **2.11.0+cu130**, Triton **3.6.0**;
checkpoint A100: Torch **2.14.1+cu130**, Triton **3.8.0**.
Transformers5.22.2, PEFT0.21.2, accelerate1.15.0, bitsandbytes0.50.2.
Portable-resume cho phép một số khác biệt môi trường, vẫn kiểm dataset/parent/
hyperparameters. Cho phép resume không đồng nghĩa bitwise-identical giữa hai GPU.

## 7. Phân biệt bằng chứng và giả thuyết terminate

- Có lượt cell `KeyboardInterrupt`/pip cancelled: chỉ chứng minh cell bị ngắt.
- Có lượt HTTP410 `sandbox terminated`: chứng minh sandbox mất, không tự chỉ ra lý do.
- Một số ngắt trùng Pair scratchpad timeout; mối quan hệ nhân quả chưa được xác minh.
- Đã thử native enqueue và chỉ đọc file API; bản single-GPU vẫn bị terminate.
- Cgroup memory.current/max/peak/events trong monitor live đều **null**: không có
  bằng chứng OOM. Không báo chắc chắn “32GB RAM không đủ” hoặc “MoLab cấm train”.
- `/proc/meminfo` lần cuối báo MemTotal≈160GiB, MemAvailable≈155GiB trong lúc build;
  đây có thể là view của sandbox, không chứng minh quota thật. Không kết luận GPU
  96GB thì host RAM cũng 96GB. Monitor local mới có thêm process-tree RSS fallback;
  phiên live đã import bản cũ trước sửa này, nên fallback chưa được kiểm chứng.

Monitor live cố đồng bộ vào:
`ZAIC/khoa/results/round4_molab_probe_20261114_0040_to_0050/`
gồm resources.jsonl, install_train.log, install_kernels.log. Không thấy sync error
trước khi phiên tắt, nhưng **Claude cần kiểm tra file trên Drive**, không mặc định
đã upload đủ phần cuối. Tránh in credential khi kiểm tra.

## 8. Cách Claude tiếp quản live notebook

1. Dùng skill `marimo-pair` của repo `marimo-team/marimo-pair`. Skill đã cài local
   tại `C:/Users/ASUS/.codex/skills/marimo-pair/SKILL.md`; Claude đọc skill tương ứng.
2. Xin URL Pair mới khi người dùng thật sự mở lại phiên; ảnh cũ có URL chết và token
   bị che. Không đoán token. Người dùng đã cho phép sửa notebook và chạy probe 40→50.
3. GET `<base>/api/sessions`, chọn theo path
   `/marimo/molab_round4_resume_v1/molab_round4_resume.py`; session ID đổi theo phiên.
4. Lệnh kernel đầu tiên bắt buộc: `import marimo._code_mode as cm; help(cm)`.
   Sau khi thành công mới dùng cm.get_context(). Đọc code/status trước sửa.
5. Notebook live là source of truth. Sửa cell qua cm.edit_cell/create_cell;
   không ghi trực tiếp notebook .py trên disk khi kernel đang mở.
6. Windows client phải `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`;
   bộ nhận log cp1252 từng chết khi pip in thanh tiến độ Unicode.
7. Với bước dài, enqueue native command rồi kết thúc request Pair sớm. API đã kiểm:

```python
from marimo._runtime.commands import UpdateUIElementCommand
ctx = cm.get_context()
ctx.enqueue_command(UpdateUIElementCommand(
    object_ids=[ctx.globals["run"]._id], values=[True]))
```

Hoặc ExecuteCellsCommand(cell_ids=[...], codes=[...]) với code cell hiện hành.
Đây là agent scratchpad API; không thêm cm vào code notebook production.

8. Khi job chạy, theo dõi **Files API**, tránh scratchpad request làm kernel bị ngắt:
   - GET `/api/files/download?path=/tmp/zaic_molab/install_kernels.log`
   - POST `/api/files/list_files`, JSON `{"path":"/tmp/zaic_molab/..."}`
   - POST `/api/files/file_details`, JSON `{"path":"/proc/meminfo","maxBytes":4000}`
   Kiểm HTTP status và content-type trước parse JSON. 410 có thể là text, không JSON.
9. Không đưa bước dài vào request HTTP chờ đồng bộ rồi kết luận im lặng là treo.
   HTTP200 hoặc enqueue thành công không chứng minh build/train hoàn tất.

## 9. Việc nên làm tiếp theo, theo thứ tự

1. Đọc báo cáo này và logs trên Drive. Chốt rằng nguồn an toàn vẫn là Colab0040.
2. Không lặp reconnect + cùng native build mà không có giả thuyết/đo mới.
3. Ưu tiên tránh source build trên MoLab: tìm/build wheel đúng Python/Torch/CUDA/ABI
   và có sm_120, sau đó kiểm forward/backward. Wheel Colab không tự tương thích.
   Hoặc nhờ MoLab hỗ trợ xác định termination event từ notebook/timestamp/log.
4. Nếu tiếp tục thử MoLab, giới hạn probe, bảo toàn log/wheel/checkpoint trên Drive.
   Không SSH, tạo dịch vụ chạy nền ngoài notebook hay tìm cách né giới hạn nền tảng.
5. Chỉ khi kernel tests qua mới resume0040→0050. Xác minh adapter + optimizer state
   được lưu và upload đủ, portable_resume_audit, train_status paused steps50.
6. Sau đó đo wall time/step và peak VRAM; mới quyết định có đáng chuyển phần còn lại
   khỏi Colab. Có thể tiếp tục trên Colab từ0040 nếu MoLab không ổn định.

Không cần sinh lại dataset, thu lại1319 câu, train lại base hay đổi policy agent để
giải quyết lỗi hạ tầng này. Người dùng muốn thao tác ít; không yêu cầu upload toàn bộ
repo/model/database nhiều lần. Chưa commit hoặc push trong đợt này.

## 10. Prompt ngắn người dùng có thể gửi Claude

> Đọc khoa/HANDOFF_MOLAB_TO_CLAUDE_20261114.md rồi
> khoa/HANDOFF_ROUND4_20261114.md và source khoa/molab_round4_resume_v1/.
> Tiếp quản việc resume Colab checkpoint-0040 trên MoLab; chưa có0050.
> Các phiên bị terminate khi build causal-conv1d, kể cả single-sm120.
> Kiểm log và tìm cách tránh build hoặc xác định nguyên nhân terminate trước khi
> retry. Giữ nguyên dataset/hyperparameters/optimizer state; chỉ probe40→50.
