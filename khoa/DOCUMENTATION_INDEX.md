# Chỉ mục tài liệu

- [Private Test V2 trên A100 40 GB](PRIVATE_TEST_V2_A10040.md) hướng dẫn chạy bộ 500 câu BTC phát hành ngày 27/11.

Cập nhật 14/11/2026. Tài liệu trong repo trải qua nhiều flow; đọc theo nhóm dưới đây để tránh dùng cấu hình cũ.

## Hướng tiếp tục hiện hành (14/11/2026)

- [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md): **source of truth** — cấu hình đã nộp Docker (public 0.636), luật dữ liệu, độ phủ SFT, vòng 4 (collection 1.264 câu) và các bước tiếp theo.
- [docker/README.md](docker/README.md), [docker/TRAINING_README.md](docker/TRAINING_README.md): nội dung `/code` và `training_code` trong image đã nộp.
- Lịch sử (đã xong): [Teacher data guide](TEACHER_DATA_GUIDE.md) (H1, cont102 public 0.609), [Task từ Claude](TASK_TEACHER_DATA_CODEX.md), [FINAL_TEACHER_CONTINUATION_GUIDE.md](FINAL_TEACHER_CONTINUATION_GUIDE.md) (run train trên public — bị loại).

## Hiện hành

1. [HANDOFF_CONTINUATION_20261110.md](HANDOFF_CONTINUATION_20261110.md): lịch sử run 250-step, test554 collection và dataset continuation (đã được thay bởi HANDOFF_ROUND4).
2. [README.md](README.md): trạng thái và entry point.
3. [PLAN_RESEARCH_TO_FINETUNE_20261107.md](PLAN_RESEARCH_TO_FINETUNE_20261107.md): kế hoạch nghiên cứu và lịch sử quyết định đầy đủ.
4. [LORA_V2_A100_GUIDE.md](LORA_V2_A100_GUIDE.md): cấu hình warm-start/eval; phần continuation 10/11 thay thế các con số dataset cũ.
5. [TRAIN_LORA_A100.md](TRAIN_LORA_A100.md): trainer A100 và môi trường kernel.
6. [COLLECT1319_GUIDE.md](COLLECT1319_GUIDE.md): lịch sử thu train1319; collection này đã hoàn tất.
7. [PUBLIC1000_G4_9B.md](PUBLIC1000_G4_9B.md): run public tốt nhất đã đo với 9B-only.
8. [analysis/lora_eval_a10040_20261108_082420_433359.md](analysis/lora_eval_a10040_20261108_082420_433359.md): kết quả adapter v1 trên 631 câu.
9. [analysis/lora_followup_priorities_20261108.md](analysis/lora_followup_priorities_20261108.md): các lỗi và ưu tiên trước v2.
10. [CLEANUP_20261109.md](CLEANUP_20261109.md): artifact đã dọn, backup và phạm vi Git ignore.

## Tham khảo còn giá trị

- [SQL_OPERATIONAL_REVIEW.md](SQL_OPERATIONAL_REVIEW.md), [GENERALIZATION_REVIEW.md](GENERALIZATION_REVIEW.md): coverage nghiệp vụ và giới hạn tổng quát hóa.
- [CODEPATH_G4_TEST.md](CODEPATH_G4_TEST.md), [SANDBOX_RETRY23_G4.md](SANDBOX_RETRY23_G4.md): lịch sử sửa sandbox/code path.
- [PILOT760_G4.md](PILOT760_G4.md): nguồn của 300 câu code-only và 460 validation.
- [V10_A100_TEST.md](V10_A100_TEST.md): lịch sử flow v10; không phải hướng chạy hiện hành.

## Lịch sử

Các file `PLAN_V8_PUBLIC.md`, `PLAN_V10_VOTE.md`, `HANDOFF_V9_RESULTS_TO_CLAUDE.md`, `HANDOFF_V10_TO_CODEX.md`, tài liệu H200, 9B+4B verifier và `history/` được giữ để truy vết quyết định. Chúng không mô tả pipeline thu dữ liệu/fine-tune hiện tại.

`khoa/results/`, `drive_upload_*`, cache, ZIP và corpus SFT sinh ra đều bị Git ignore. Xem [training artifact note](../training/ARTIFACTS.md) trước khi xóa dữ liệu local.
