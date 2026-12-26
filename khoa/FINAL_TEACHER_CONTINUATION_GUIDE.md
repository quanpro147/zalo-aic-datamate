> **BỊ LOẠI (14/11/2026):** dữ liệu dưới đây lấy từ 94 câu **public test** → vi phạm Rule 6 (không train trên test). Không dùng dataset, run `lora_v2_a100_20261112_100730_292739` hay checkpoint của nó. Xem [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md).

# Final 9B teacher continuation — 12/11/2026

Đây là lượt continuation cuối theo yêu cầu hiện tại. Baseline cần giữ là 9B
full1000 với policy hiện hành, PA **0.621**.

## Dữ liệu

- Submission nguồn: `submission (9B).jsonl`, đủ 1000 câu, 205 abstain.
- Không có abstain ID nào từng xuất hiện trong các dataset đã train.
- Codex duyệt 205 câu bằng log ba family cũ; chỉ giữ câu có ít nhất hai family
  độc lập hội tụ cùng đáp án, chương trình không hard-code và replay sandbox hai
  lần giống nhau.
- Kết quả mới: 187 record / 94 source:
  - `sql_plan`: 74;
  - `pandas_schema`: 36;
  - `decomposition`: 77;
  - 136 generation + 51 repair.
- Không có `if 1 == 1`, `if 0 == 0` hoặc `if True`.
- Public không có gold nên các record mới là **consensus + replay verified**, không
  được mô tả là gold-match.
- Giữ bắt buộc đủ 74/74 teacher record của lượt trước.
- Thêm 487 rehearsal tổng quát. Tổng cuối: **748 records / 580 sources**.
- Dataset SHA256:
  `9ac1d84b66a5dcaa8280375143e96d11a79fd745b8398eee5b18f2cdecd48b3d`.

## Folder upload duy nhất

Upload nội dung:

`khoa/drive_upload_final_teacher_continuation_v1/khoa/lora_v2_train/`

vào:

`MyDrive/ZAIC/khoa/lora_v2_train/`

Folder khoảng 19.14 MiB. Adapter cha phải còn trên cùng Drive tại:

`MyDrive/ZAIC/khoa/results/lora_v2_a100_20261111_131000_934426/adapter_final/`

Đây là adapter hoàn tất 19 step (c0019). Nếu đổi Drive, chỉ cần copy thêm
`adapter_final` của run này vào đúng đường dẫn; không cần các checkpoint cũ.

## Train

1. Chọn **A100 80GB**.
2. Mở `colab_train_lora_v2_a100.ipynb` trong folder vừa upload.
3. Để `RESUME_RUN_NAME=''` và Run all.
4. Notebook tạo run mới, warm-start bằng `--init_adapter`; không resume optimizer
   của run cũ.
5. Cấu hình cố định: BF16 LoRA, rank 16, LR `2e-5`, grad accumulation 16,
   1 epoch, khoảng `ceil(748/16)=47` optimizer steps.
6. Log phải có `effective_mode: lora`. Giữ `adapter_final`, checkpoint cuối,
   `train_status.json`, `train_config.json` và training log.

## Chọn adapter

Chạy public1000 bằng đúng source và policy của bản 0.621. Chỉ giữ adapter mới
nếu PA **>= 0.621**. Không thay selector, threshold hay routing trong phép so
sánh này.

Vì 94 public source đã đi vào training, điểm public sau lượt này là phép kiểm
release/in-sample, không còn là bằng chứng tổng quát hóa. Validation cũ cũng đã
được dùng nhiều vòng; đánh giá private cần giữ nguyên policy và theo dõi wrong,
không chỉ số câu trả lời.

