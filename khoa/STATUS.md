# Trạng thái hiện hành

> **15/11/2026:** vòng 4 train xong (c0414). Public: **9B-only 0.637, 9B+4B@0.95 0.642** (tốt nhất, thay c0021 0.636). Docker bundle mới: `drive_upload_docker_v5/` (chưa build image/chưa nộp lại).
>
> **14/11/2026 — ĐỌC TRƯỚC:** [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md) là source of truth. Tóm tắt:
> - Public tốt nhất **0.636** = 9B c0021 (`lora_v2_a100_20261112_144332_752036/checkpoint-0021`) + 4B verifier @0.95; 9B-only 0.629.
> - Docker Test Solution đã nộp thành công (`zaic2026_datamate_fithcmus-6.tar.gz`, MD5 `4980f5646050d11765da1b03bcd3bd86`).
> - Vòng 4 đã phủ đủ 1.264/1.264 source mới; cộng lineage cũ thành đúng 3.000/3.000 câu gốc, public overlap 0. Train upload chính thức: `drive_upload_round4_train_a10080_complete_v2/khoa/lora_v2_train` (6.610 records, 414 steps, warm-start c0021, LR2e-5, 1 epoch).
> - Run `lora_v2_a100_20261112_100730_292739` train trên câu public → **cấm dùng** (Rule 6).
>
> Phần dưới là trạng thái cũ (10–11/11), chỉ để truy vết.

> **11/11/2026 (Codex):** public 0.609 (9B+LoRA cont102). 4B selector không chuyển giao được. Codex đã tự viết và sandbox/replay kép thành công **74/74** program cho nhóm train khó; không gọi model API. Dataset cuối có 74 teacher + 222 rehearsal =296 records. Folder A10080 sẵn sàng tại `khoa/drive_upload_codex_teacher_ready/khoa/lora_v2_train/`; hướng dẫn: [TEACHER_DATA_GUIDE.md](TEACHER_DATA_GUIDE.md). Docker 2×5090 vẫn là việc song song.


Cập nhật: **10/11/2026**. Đọc chi tiết tại [HANDOFF_CONTINUATION_20261110.md](HANDOFF_CONTINUATION_20261110.md). Đây là entry point ngắn; tài liệu cũ chỉ dùng để truy vết.

## Đang làm

Chuẩn bị continuation fine-tune trên **A100 80GB** từ adapter LoRA v2 đã hoàn tất 250 step.

- Parent run: `lora_v2_a100_20261109_111710_122053/adapter_final`.
- Parent dataset: 3.989 records, 250 optimizer steps, hoàn tất.
- Continuation dataset: **1.618 records / 725 source questions**.
- Thành phần: 1.218 records mới từ test residual + 400 rehearsal records.
- Task: 888 generation, 269 repair, 461 intent.
- Output SHA256: `12751fa47faf21a823a992e476a8768c8a79323c20545e25b66f8e1859c17623`.
- Cấu hình: BF16 LoRA, rank16, LR `1e-5`, grad accumulation16, 1 epoch, khoảng102 optimizer steps.
- Bắt đầu run mới bằng `--init_adapter`; không `--resume checkpoint-0250` vì dataset đã đổi.

Training bundle trên Drive: `khoa/test554_continuation_training_bundle/khoa/lora_v2_train/`.

## Trạng thái dữ liệu

| Partition | Số câu | Trạng thái sử dụng |
|---|---:|---|
| Train | 1.815 | Đã dùng để thu SFT/train và phát triển flow |
| Validation | 631 | Regression set đã xem nhiều lần; chưa dùng trong continuation SFT |
| Test | 554 | **Đã dùng làm nguồn train**, không còn là test: 149 direct audit + 405 residual gold-filter |
| Public | 1.000 | Không có gold theo ID; chỉ có PA leaderboard |
| Private | Chưa biết | Đánh giá cuối duy nhất chưa mở |

Collection test residual đã hoàn tất 12/12 chunks. Postprocess giữ 887 code replay đúng +331 intent đúng =1.218 records từ376/405 source questions. 48 pending,536 negative và8 intent rejected đã bị loại. 29 source chưa có positive record.

## Mốc chất lượng

| Mốc | Kết quả | Diễn giải |
|---|---:|---|
| Public full agent 9B-only | **0.560 PA** | Public tốt nhất của full pipeline đã báo |
| Extended-fast diagnostic v4 | **0.483 PA** | Diagnostic deterministic; không thay base0.560 |
| Adapter v1 validation631 | `0.928685 PA` | 592 đúng / 6 sai / 33 abstain |
| LoRA v2 checkpoint100 validation631 | **`0.942948 PA`** | 605 đúng / 10 sai / 16 abstain |
| LoRA v2 checkpoint250 | Chưa eval | Không suy ra tốt hơn checkpoint100 trước khi đo |
| Continuation adapter | Chưa train/eval | Bước hiện tại |

## Sau khi continuation train hoàn tất

1. Xác minh status, parent/data/model hash và adapter load.
2. Eval checkpoint250 và continuation trên cùng source + cùng validation631.
3. So full631, residual460, code-fixed139, route/family, transition, oracle và wrong/abstain.
4. Không đánh giá trên test554.
5. Chỉ chạy public1000 nếu regression có tín hiệu tốt; giữ base0.560 làm đối chứng.
6. Audit 29 source không có positive record và nhóm unanswerable nếu cần vòng dữ liệu tiếp.

## Giới hạn

- `semantic_review_complete=false`: gold-match/replay chưa phải chứng nhận ngữ nghĩa thủ công.
- Validation không phải holdout sạch; public score tổng cũng không cho nhãn theo ID.
- 4B selector chưa nằm trong flow hiện hành và chưa có ablation mới.
- Docker/private end-to-end chưa được đóng băng với continuation adapter.

## Artifact không được xóa

- Run 250-step gồm `adapter_final`, `checkpoint-0250`, config/status/log.
- Run collection test554 và `postprocess_v1`.
- `test554_continuation_training_bundle`.
- Dataset factored 3.989 records dùng làm nguồn rehearsal.
- Submission public và các manifest/hash nhỏ.
# Trạng thái mới nhất — Round 4 complete v2 (14/11/2026)

- Collection bị dừng đã được tận dụng: 510 code logs + 500 intent logs → 1.287 SFT records/424 sources sau replay.
- Codex compiler bổ sung toàn bộ phần còn thiếu; riêng đợt cuối 345/345 source đều chạy sandbox hai lần và khớp gold, không chèn đáp án literal.
- Độ phủ theo lineage: 1.736 source cũ + 1.264 source Round 4 = 3.000/3.000 câu gốc; public overlap 0.
- Dataset train cuối: 6.610 records/2.692 source trong lượt continuation, 414 optimizer steps, SHA `934beebdb18cc55c7d19fd50a7856234514851c6a3751c5d04b79540bf526944`.
- Train chính thức: `drive_upload_round4_train_a10080_complete_v2/khoa/lora_v2_train`, warm-start c0021, BF16 LoRA r16, LR 2e-5, 1 epoch.
- Sau train chạy `drive_upload_round4_public1000_v2/khoa/colab_public1000_lora.ipynb`; điền tên run Round4 mới. Giữ adapter chỉ khi public policy hiện tại vượt 0.636.
- Chi tiết và SHA: [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md).

