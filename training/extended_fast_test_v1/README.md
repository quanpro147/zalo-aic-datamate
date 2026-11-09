# Extended-fast test residual v1

CPU replay của deterministic contracts hiện tại trên test nội bộ theo yêu cầu ngày 07/11/2026. Route được quyết định trước khi mở gold. Sau đó gold được dùng để audit độ đúng và sao chép nhãn residual.

| Split | Nguồn | Extended fast | Đúng | Sai | Residual cần model |
|---|---:|---:|---:|---:|---:|
| Test | 554 | 149 | **149** | **0** | **405** |

Precision direct là 100% với gold hiện tại. PA cố định do direct đóng góp là `149/554 = 0.268953`. Kiểm tra chéo qua `Agent.solve` với mọi model call bị cấm cũng cho 149 selected, 149 correct, 0 wrong, 0 model events.

Từ lần audit này, gold test đã được mở để chấm direct. Test 554 không còn là holdout chưa xem và chỉ nên dùng làm regression. Không dùng điểm hoặc lỗi theo ID của test để chọn checkpoint rồi tiếp tục báo nó như đánh giá cuối độc lập.

Artifact:

- `test/extended_fast_predictions.jsonl`: 149 đáp án direct;
- `test/extended_fast_audit.json`: prediction, gold, metric/evidence và cờ đúng/sai;
- `test/residual/`: 405 câu cần model cùng nhãn offline;
- `manifest.json`: hash, provenance và phân rã kết quả.

Báo cáo kiểm tra qua Agent: `khoa/analysis/extended_fast_test_v1_agent_audit.json`.
