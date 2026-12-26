# Bàn giao vòng 4 — 14/11/2026

Source of truth hiện hành. Thay thế [HANDOFF_CONTINUATION_20261110.md](HANDOFF_CONTINUATION_20261110.md) và [TEACHER_DATA_GUIDE.md](TEACHER_DATA_GUIDE.md) cho mọi việc từ ngày 14/11.

> **Bàn giao MoLab mới nhất:** [HANDOFF_MOLAB_TO_CLAUDE_20261114.md](HANDOFF_MOLAB_TO_CLAUDE_20261114.md).
> Round4 đã train một phần trên Colab, run `lora_v2_a100_20261114_071730_113063`,
> checkpoint an toàn `checkpoint-0040`. Probe MoLab40→50 chưa thành công; sandbox
> liên tục terminate trong lúc build CUDA, chưa xác nhận checkpoint0050. Đọc tài
> liệu MoLab trước khi xử lý hạ tầng; các mục collection/“việc tiếp” bên dưới có
> đoạn lịch sử đã được phần cập nhật complete-v2 thay thế.

## Cập nhật cuối 14/11 — đã phủ đủ 3.000/3.000 câu gốc

- Run `collect_round4_g4_coder_20261114_024317_026220` có **510 code logs** và **500 intent logs**. Hậu xử lý partial hợp lệ tạo **1.287 records / 424 sources**; code replay đạt 1.035/1.037 candidates.
- Codex không gọi model API. 345 source còn lại đã được thực thi bằng compiler đọc đúng schema từng ngành, compile và sandbox replay hai lần; gold chỉ là oracle accept/reject, không được chèn vào program. Kết quả: **345/345 source đạt** = 183 deterministic contract + 117 family compiler + 45 final-tail compiler.
- Round 4 hiện có **2.127 records mới / 1.264 source mới**. Ghép với `covered_ids.json` (1.736 source cũ) cho đúng **3.000/3.000 source gốc**, giao bằng 0, thiếu 0, public overlap 0.
- Dataset continuation chính thức mới: **6.610 records / 2.692 source trong lượt này**, gồm 2.127 records mới + 4.483 rehearsal tất định; SHA256 `934beebdb18cc55c7d19fd50a7856234514851c6a3751c5d04b79540bf526944`. Không cần nhét cả 3.000 source vào một epoch: 1.736 source cũ đã nằm trong lineage/checkpoint; rehearsal giữ 4.483 record cũ để chống quên.
- Gói train chính thức: `khoa/drive_upload_round4_train_a10080_complete_v2/khoa/lora_v2_train`. A10080, warm-start `lora_v2_a100_20261112_144332_752036/checkpoint-0021`, BF16 LoRA r16, LR 2e-5, grad accumulation 16, 1 epoch, **414 optimizer steps**. Package đã unpack lại đủ 6.610 records và khớp SHA.
- Gói public chính thức sau train: `khoa/drive_upload_round4_public1000_v2/khoa`. Thay `REPLACE_WITH_ROUND4_TRAIN_RUN` trong notebook bằng tên run mới; adapter `adapter_final`; policy 9B hiện tại + selector4B `selector4b_20261110_180828_112799` @ 0.95. Release gate vẫn là **> 0.636**.
- Artifact kiểm toán: `training/round4_partial_postprocess_v1`, `training/round4_codex_v3`, `training/round4_remaining_contract_v4`, `training/round4_manual_tail_v1`, `training/round4_final45_v2`, `training/round4_final_complete_v2`. `round4_final_v1` và train upload v1 đã bị bản complete v2 thay thế.

## Cập nhật 15/11 — train vòng 4 XONG (molab)

- Chuỗi run: Colab `lora_v2_a100_20261114_071730_113063` (→c0040) → molab
  `round4_molab_20261114_from0040` (c0050…c0160, sandbox chết ~02:15) → molab
  `round4_molab_20261115_from0160` (c0170…c0414). Run cuối: `train_status=completed`, 414 steps,
  6610 records / 2692 sources, data_sha256 `934beebd…`, reload_forward_loss 1.2e-4, ~72–80 s/step trên RTX PRO 6000.
- Trên Drive chỉ có `checkpoint-NNNN` (không upload `adapter_final`); **checkpoint-0414 = adapter cuối**.
  checkpoint_state.config == train_config.json (merge_pilot_lora sẽ chấp nhận).
- **Public 15/11: c0414 9B-only 0.637, c0414 + 4B@0.95 0.642** → thay c0021. Docker builder đã chuyển sang c0414:
  `tools/build_docker_bundle.py` → `khoa/drive_upload_docker_v5/` (docker_bundle + zip). Model dir trong image đổi tên
  thành `/code/models/qwen35_9b_datamate`; training_code gói thêm data round 4 + log 2 segment resume
  (`lora_v2_a100_20261114_071730_113063`, `round4_molab_20261114_from0040`; segment này thiếu train_config.json trên
  Drive → assemble lấy config từ checkpoint_state.json).
- (Cũ) public1000 + 4B@0.95 trên c0414. Package: `khoa/drive_upload_public1000_round4_c0414/`
  (`build_public_lora_upload.py --train_run round4_molab_20261115_from0160 --adapter_subdir checkpoint-0414
  --selector_run selector4b_20261110_180828_112799 --selector_threshold 0.95`). Chỉ thay c0021 nếu > 0.636.
- Bug molab đã sửa (v11): kernel marimo export `PYTHONSAFEPATH=1`/`PYTHONPATH`/`LD_LIBRARY_PATH`/`CUDA_HOME`
  → trainer không import được `train_kernels`; `run_molab_resume.main` giờ xoá 4 biến này.

## 1. Luật bắt buộc (không được vi phạm)

1. **Không bao giờ train trên public/private test** (guideline Rule 6: không train trên test, không thu thập đáp án test). Run `lora_v2_a100_20261112_100730_292739` đã train trên 94 câu public (`training/teacher_final_v1/public_trained_ids.json`) → **bị loại vĩnh viễn**, không dùng checkpoint, dữ liệu hay kết quả của nó.
2. `khoa/tools/build_lora_v2_train_upload.py` có `assert_no_holdout_sources()`; mọi dataset train phải đi qua guard này. Chỉ được nới cho **validation631** ở vòng 4 (xem §5), public luôn bị chặn.
3. Không đọc gold lúc inference; không có logic theo ID câu hỏi/business; không hard-code đáp án hay ID trong program.
4. Điểm public chỉ dùng ở mức nhóm/policy/checkpoint; người dùng quyết định mọi lần nộp.
5. Không sửa `data_raw/`; không commit/push nếu người dùng chưa yêu cầu; không in/đóng gói key trong `khoa/remote/.state`.
6. Không chạy API trả phí nếu chưa được duyệt.

## 2. Cấu hình đã nộp (Docker Test Solution — nộp thành công 14/11)

| Thành phần | Giá trị |
|---|---|
| 9B | Qwen3.5-9B @ `c202236235762e1c871ad0ccb60c8ee5ba337b9a` + adapter **c0021** = `lora_v2_a100_20261112_144332_752036/checkpoint-0021`, merged BF16 |
| 4B verifier | Qwen3.5-4B @ `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` + `selector4b_20261110_180828_112799/verifier/adapter_final`, merged; ngưỡng **0.95** |
| Policy 9B | code vote chase K3, min 2 phiếu từ 2 family, đáp án ~0 cần 3 phiếu, max_retries 2, repair_policy fallback, fast_disagree code, no_verifier, repair_cap 90, time_budget 360 s, 4 workers |
| Image | `zaic2026_datamate_fithcmus-6.tar.gz`, MD5 `4980f5646050d11765da1b03bcd3bd86`; build bằng `khoa/colab_build_docker.ipynb` + `khoa/drive_upload_docker_v4/docker_bundle.zip` |
| Code Docker | `khoa/docker/` (pipeline.py, predict.sh, image_writer.py, assemble.py, README, TRAINING_README, reproduce_training.py); bundle: `khoa/tools/build_docker_bundle.py` |

Docker hiện chỉ dùng **GPU 0** cho 9B (`stage_9b`, `CUDA_VISIBLE_DEVICES=0`); GPU 1 chỉ chạy 4B ở cuối.

## 3. Kết quả public1000 (PA = (C−W)/1000)

| Run | Đúng | Sai | Abstain | PA |
|---|---:|---:|---:|---:|
| c0102 9B-only | 704 | 95 | 201 | 0.609 |
| c0019 9B-only | 708 | 87 | 205 | 0.621 |
| c0019 + 4B@0.95 | — | — | — | 0.621 |
| c0021 9B-only | 707 | 78 | 215 | 0.629 |
| c0021 + 4B@0.95 | 725 | 89 | 186 | 0.636 |
| c0414 (vòng 4) 9B-only | — | — | — | 0.637 |
| **c0414 (vòng 4) + 4B@0.95** | — | — | — | **0.642** (tốt nhất, 15/11) |
| fast + extended_fast only (không abstain) | — | — | — | 0.515 |
| union c0019 + fill 0.609 | — | — | — | 0.608 |

Nhận xét chính:
- Các vòng train chủ yếu **giảm sai** (95→78), số đúng gần như phẳng (704→707) → lặp lại dữ liệu cũ ít dư địa.
- Fast/extended_fast ≈98% chính xác; nhánh code ≈69–71%.
- Abstain của c0019 (205): 151 `insufficient_votes` (3 program ra 3 đáp án), 51 "winning cluster matches neither valid intent" (4B xử lý nhóm này), 3 khác.
- Thời gian c0019 trên A100 40GB, 1 GPU, 4 workers: **14.522 s ≈ 4h02** cho 1.000 câu (median 6 s, p90 150 s, max 287 s). Giới hạn Docker là 6 h, private chưa biết số câu.

## 4. Độ phủ dữ liệu train (đã kiểm 14/11)

Lineage đã train (6 dataset): v1_lora_a100 (462) → v2_clean (763) → collect1319 (3.989) → test554 continuation (1.618) → Codex H1 teacher (296, ra c0102) → Claude H2 teacher (326, ra c0019/c0021).

| Nhóm | Câu | Có SFT | Chưa có |
|---|---:|---:|---:|
| Train residual | 1.319 | 1.255 | 64 |
| Train direct (extended_fast trả lời trực tiếp) | 496 | 76 | 420 |
| Test554 residual | 405 | 405 | 0 |
| Test554 direct | 149 | 0 | 149 |
| validation631 (6 business chưa từng train) | 631 | 0 | 631 |

Public dùng 14 business, **không trùng** business nào của train (30 business: train 18, validation 6, test 6). Vì vậy validation631 (6 business mới) là nguồn dữ liệu giá trị nhất còn lại.

## 5. Vòng 4 — dữ liệu và package đã hoàn tất

**Mục tiêu dữ liệu đã đạt:** đủ positive SFT cho 1.264/1.264 câu provided-train trước đó chưa có SFT. Bước tiếp theo là train continuation từ c0021, chạy public1000 + 4B, rồi chỉ giữ adapter nếu vượt release gate.

**Hệ quả chấp nhận:** sau vòng này validation631 không còn là regression set; chọn checkpoint chỉ bằng public (mức checkpoint/policy). Ngưỡng 4B giữ 0.95, không tune lại.

### 5.1 Freeze & bundle (xong)
- `khoa/tools/build_round4_collection.py` → `training/collect_round4_v1/` (1.264 câu: 631 validation + 420 train direct + 149 test554 direct + 64 train residual; 13 chunk code + 13 chunk intent, 100 câu/chunk; `groups.json` ghi ID từng nhóm; `allowed_ids.json`; gold chỉ ở `postprocess_gold/`). Kiểm: 0 câu trùng public.
  - Danh sách ID đã có SFT: `training/collect_round4_inputs/covered_ids.json` (1.736 ID, từ 6 dataset lineage).
- `khoa/tools/build_collect_round4_upload.py` → `khoa/drive_upload_collect_round4_v3/khoa/` (dùng v3; v1/v2 lỗi notebook). Collector = c0021.

### 5.2 Collection GPU (đang chạy trên G4)
- Run: `MyDrive/ZAIC/khoa/results/collect_round4_g4_coder_20261114_013142_103746`.
- Tốc độ: ~21 phút/chunk code trên G4; chunk intent ~1–2 phút (in `abstain` là đúng: intent-only không dự đoán).
- `code_002` có 1 câu lỗi Python trong agent (`completed_with_errors`). Notebook v3 chấp nhận tối đa 5 lỗi/chunk loại này (ghi `accepted_question_errors` + `original_status` vào `run_status.json`), vẫn dừng với lỗi infrastructure/business_init/deadline. **Cần xem traceback** (in dòng `CHẤP NHẬN LỖI CÂU ...` hoặc đọc `run_status.json` của chunk) — lỗi này cũng làm câu tương tự abstain trong Docker.
- Bị ngắt → giữ `RESUME_RUN_NAME`, Run all lại.
- **Không upload bundle khác vào `MyDrive/ZAIC/khoa/`** cho tới khi postprocess xong: postprocess kiểm SHA source agent so với snapshot collection.

### 5.3 Việc tiếp theo (theo thứ tự)

1. **Postprocess CPU**: `khoa/colab_process_collect_round4.ipynb`, điền `RUN_NAME`. Chạy `collect1319_postprocess.py` không có `--previous_packed` → `postprocess_v1/sft_experimental.jsonl` (chỉ record mới). Tải run về `khoa/results/`.
2. **Teacher program** cho câu vẫn không có positive record (dự kiến chủ yếu validation khó + phần 64 residual). Cách làm giống H2 (`khoa/tools/build_claude_h2_sft.py`, `training/teacher_v1/claude_h2_programs/`):
   - program viết tay theo rulebook, lưu nguyên văn; chạy 2 lần trong sandbox production, giữ khi khớp gold; cấm literal đáp án/ID;
   - prompt = prompt 9B đã lưu trong log collection (system prompt + `"\n"` + `contract_instruction('code')`); thiếu `response` thì dùng placeholder;
   - quy ước rulebook: doanh thu = đơn không huỷ, không trả; khách = mã (hoặc tên nếu shop không có mã), loại khách lẻ; nợ = đơn `ghi_no` không huỷ, nợ mới = tổng − trả trong ngày mua, thu nợ = trả sau ngày mua; ngoài phạm vi dữ liệu/thiếu cột → unanswerable.
3. **Ghép dataset**: record mới (collection + teacher) + rehearsal tất định ≈ **1 mới : 3 cũ** từ 6 dataset lineage (seed cố định), như `build_claude_h2_sft.py`.
   - Sửa guard trong `build_lora_v2_train_upload.py`: thêm cờ tường minh (vd `--allow_validation_round4`) chỉ bỏ chặn ID thuộc `training/splits_v1/validation`; **public vẫn raise**. Ghi `holdout_policy` mới vào manifest.
4. **Train**: init từ `lora_v2_a100_20261112_144332_752036/checkpoint-0021` (`--init_adapter`, không `--resume`), cùng hyper-param với `train_config.json` của run 752036 (BF16 LoRA r16, grad_accum 16, 1 epoch, `--save_steps 10`). Bundle theo mẫu `khoa/drive_upload_claude_h2_train_v2/`.
5. **Public1000 + 4B@0.95** cho vài checkpoint (`khoa/tools/build_public_lora_upload.py --train_run ... --adapter_subdir checkpoint-XXXX --selector_run selector4b_20261110_180828_112799 --selector_threshold 0.95`). Chỉ thay c0021 nếu điểm public > 0.636.
6. **Docker cải tiến** (độc lập với training, có thể làm song song):
   - **9B trên 2 GPU**: chia câu thành 2 shard (cân theo business), mỗi shard một `colab_public_workflow.py` với `CUDA_VISIBLE_DEVICES` riêng, `--run_dir`/port server riêng, gộp `working_submission` + logs; watcher đồng bộ cả hai; 4B chạy sau trên GPU 1 (hoặc ngay khi shard GPU 1 xong). Kỳ vọng ~2 h thay vì ~4 h cho 1.000 câu.
   - **Thêm phiếu bằng thời gian dư**: với câu `insufficient_votes` sau K3, sinh thêm program tới K5 (giữ min 2 phiếu/2 family, zero cần 3) khi còn ngân sách. Validation đã dùng cho train nên chỉ đánh giá qua public (mức policy) — người dùng quyết định nộp.
   - Cập nhật `FINAL_RUN, FINAL_SUBDIR` trong `build_docker_bundle.py` nếu đổi checkpoint; lineage/data_manifest phải gồm dataset vòng 4 và `collect_round4_v1`.
   - Test Solution chỉ 1 lần/ngày; build image ~2 h trên Colab G4/A100 80GB.

## 6. Artifact không được xóa

- `training/collect_round4_v1/`, `training/collect_round4_inputs/covered_ids.json`.
- Run collection vòng 4 trên Drive và `postprocess_v1` của nó.
- Run train 752036 (checkpoint-0021) và selector `selector4b_20261110_180828_112799`.
- `khoa/drive_upload_docker_v4/` và `zaic2026_datamate_fithcmus-6.tar.gz` trên `MyDrive/ZAIC/docker_submission/` (bản đã nộp).
- Toàn bộ dataset lineage (`data/sft/*` trong docker bundle) dùng làm rehearsal.
