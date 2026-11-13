# Codex teacher continuation — hướng chạy hiện hành

> Lượt mới nhất là final continuation từ adapter c0019, 748 records và gate
> public 0.621. Xem [FINAL_TEACHER_CONTINUATION_GUIDE.md](FINAL_TEACHER_CONTINUATION_GUIDE.md).

Không gọi Anthropic/OpenAI API. Codex đã tự viết reference program cho toàn bộ 74 câu train khó, rồi chạy từng program hai lần bằng production sandbox. Kết quả cuối:

- 74/74 source có program gold-match và replay kép.
- Không có literal final answer hoặc logic theo question/business ID trong program.
- 74 teacher records + 222 rehearsal records = **296 records / 274 sources**.
- Tỉ lệ teacher : rehearsal = 1:3; một epoch, khoảng `ceil(296/16)=19` optimizer steps.
- Teacher SFT SHA256: `881e8d565e3d07a8f369b78fc0f0f3353528b16b7c5346e5290a89044c5faefb`.
- Dataset cuối SHA256: `3b4e95344433bf0a94083fe3f0407e3ae59abc7d57f101ff7efc29713e494ef1`.

## Folder duy nhất cần upload

Upload **nội dung** folder:

`khoa/drive_upload_codex_teacher_ready/khoa/lora_v2_train/`

vào:

`MyDrive/ZAIC/khoa/lora_v2_train/`

Folder khoảng 8,75 MiB, đã chứa dataset, trainer, kernel installer, requirements, notebook và manifests. Không cần upload data_raw hay log collection để train.

## Điều kiện duy nhất trên Drive

Adapter cont102 cha phải tồn tại tại:

`MyDrive/ZAIC/khoa/results/lora_v2_a100_20261110_082011_743250/adapter_final/`

Nếu đổi Google Drive account, copy nguyên folder run trên sang đúng đường dẫn này. Không cần copy các checkpoint khác nếu chỉ train continuation.

## Chạy

1. Chọn Colab **A100 80GB**.
2. Mở `MyDrive/ZAIC/khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb`.
3. Để `RESUME_RUN_NAME=''` và Run all.
4. Log phải ghi `effective_mode: lora`, không phải `qlora`.
5. Notebook dùng BF16 LoRA, rank16, LR `2e-5`, grad accumulation16, một epoch và `--init_adapter` từ cont102.

Đây là run mới. Không dùng `--resume` từ cont102 vì dataset SHA đã đổi. Chỉ dùng `RESUME_RUN_NAME` nếu chính run 19-step mới này bị ngắt sau khi đã có checkpoint hoàn chỉnh.

## Sau train

Giữ `adapter_final`, checkpoint cuối, `train_status.json`, `training_config.json` và log. Sau đó eval validation631 trên cùng source với cont102. Chỉ chạy public1000 nếu validation không tăng lỗi hệ thống; mốc public cần vượt là **0.609**.

Test554 đã dùng làm training source ở vòng trước, không được gọi là unseen test.
