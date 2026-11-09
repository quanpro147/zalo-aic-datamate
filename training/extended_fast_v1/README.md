# Extended-fast residuals v1

CPU replay của deterministic contracts hiện tại trên business-disjoint train và validation. Toàn bộ route được quyết định trước khi mở `answers.jsonl`; gold chỉ được dùng sau đó để audit độ đúng và sao chép nhãn cho residual. Artifact này không chứa test; test được xử lý sau theo yêu cầu và lưu riêng tại `training/extended_fast_test_v1`.

| Split | Nguồn | Extended fast | Đúng | Sai | Residual cần model |
|---|---:|---:|---:|---:|---:|
| Train | 1815 | 496 | **496** | **0** | **1319** |
| Validation | 631 | 171 | **171** | **0** | **460** |

Precision direct trên hai split là 100% với gold hiện tại. PA cố định do direct đóng góp trên validation là `171/631 = 0.270998`; kết quả pipeline model trên 460 residual phải ghép với 171 direct để tính PA đủ 631 câu.

Mỗi split có:

- `extended_fast_predictions.jsonl`: đáp án deterministic để ghép lại sau inference;
- `extended_fast_audit.json`: câu hỏi, prediction, gold, metric/evidence và cờ đúng/sai;
- `residual/`: `questions.jsonl`, `answers.jsonl`, `rulebook.md`, `calendar.csv` dành cho inference/evaluate offline;
- `manifest.json`: hash, số lượng và phân rã theo type/metric/business.

Validation đã được kiểm tra chéo qua `Agent.solve` trong khi mọi model call đều bị cấm: 171 selected, 171 correct, 0 wrong, 0 model events. Báo cáo ở `khoa/analysis/extended_fast_validation_v1_agent_audit.json`.

Script tạo artifact: `khoa/tools/build_extended_fast_residuals.py`. Script từ chối ghi đè, mặc định chỉ xử lý train+validation, và in tiến độ `[đã xử lý/tổng]`.
