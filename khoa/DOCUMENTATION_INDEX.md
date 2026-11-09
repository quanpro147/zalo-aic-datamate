# Chỉ mục tài liệu

Cập nhật 09/11/2026. Tài liệu trong repo trải qua nhiều flow; đọc theo nhóm dưới đây để tránh dùng cấu hình cũ.

## Hiện hành

1. [README.md](README.md): trạng thái và entry point.
2. [PLAN_RESEARCH_TO_FINETUNE_20261107.md](PLAN_RESEARCH_TO_FINETUNE_20261107.md): kế hoạch nghiên cứu, dữ liệu và fine-tune đầy đủ.
3. [COLLECT1319_GUIDE.md](COLLECT1319_GUIDE.md): thu 1.319 intent + 1.019 code, resume và postprocess.
4. [LORA_V2_A100_GUIDE.md](LORA_V2_A100_GUIDE.md): warm-start adapter v2 và eval 631 câu.
5. [TRAIN_LORA_A100.md](TRAIN_LORA_A100.md): trainer A100 và môi trường kernel.
6. [PUBLIC1000_G4_9B.md](PUBLIC1000_G4_9B.md): run public tốt nhất đã đo với 9B-only.
7. [analysis/lora_eval_a10040_20261108_082420_433359.md](analysis/lora_eval_a10040_20261108_082420_433359.md): kết quả adapter v1 trên 631 câu.
8. [analysis/lora_followup_priorities_20261108.md](analysis/lora_followup_priorities_20261108.md): các lỗi và ưu tiên trước v2.
9. [CLEANUP_20261109.md](CLEANUP_20261109.md): artifact đã dọn, backup và phạm vi Git ignore.

## Tham khảo còn giá trị

- [SQL_OPERATIONAL_REVIEW.md](SQL_OPERATIONAL_REVIEW.md), [GENERALIZATION_REVIEW.md](GENERALIZATION_REVIEW.md): coverage nghiệp vụ và giới hạn tổng quát hóa.
- [CODEPATH_G4_TEST.md](CODEPATH_G4_TEST.md), [SANDBOX_RETRY23_G4.md](SANDBOX_RETRY23_G4.md): lịch sử sửa sandbox/code path.
- [PILOT760_G4.md](PILOT760_G4.md): nguồn của 300 câu code-only và 460 validation.
- [V10_A100_TEST.md](V10_A100_TEST.md): lịch sử flow v10; không phải hướng chạy hiện hành.

## Lịch sử

Các file `PLAN_V8_PUBLIC.md`, `PLAN_V10_VOTE.md`, `HANDOFF_V9_RESULTS_TO_CLAUDE.md`, `HANDOFF_V10_TO_CODEX.md`, tài liệu H200, 9B+4B verifier và `history/` được giữ để truy vết quyết định. Chúng không mô tả pipeline thu dữ liệu/fine-tune hiện tại.

`khoa/results/`, `drive_upload_*`, cache, ZIP và corpus SFT sinh ra đều bị Git ignore. Xem [training artifact note](../training/ARTIFACTS.md) trước khi xóa dữ liệu local.
