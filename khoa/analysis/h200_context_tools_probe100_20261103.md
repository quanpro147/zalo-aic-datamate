# H200: chạy lại 100 câu với context / tools / probe

Run: `results/h200_context_tools_probe100_20261103/`. Ngày 2026-11-03. Inference hoàn tất, evaluate sau inference, debug bundle đã lưu local; hai server đã dừng và khóa phiên được xóa.

## Kết quả đo

| | Run trước `h200_train100_bounded_20261103` | Run mới |
|---|---:|---:|
| Đúng | 66 | **69** |
| Sai | 18 | **9** |
| Abstain | 16 | **22** |
| PA | 0.48 | **0.60** |
| Wall inference, gồm chuẩn bị dữ liệu trong runner | 1474.328 giây | **1408.891 giây** |

Inference mới: **23 phút 28.891 giây**; toàn chuỗi start/warmup/run/evaluate/export/cleanup **1716.735 giây**, khoảng **28 phút 37 giây**. Các latency stage cộng dồn giữa workers không phải wall time.

Đúng cùng 100 câu / 30 doanh nghiệp. SHA-256 `questions.jsonl`: `9cc59ccad3290f7c1fc2893620dcdbcba9d64f8fb971d7027fa87fe7393bf480`, khớp metadata run cũ. Toàn bộ source datamate/run/remote đã snapshot trước chạy và không đổi trong lúc chạy. Gold chỉ được đọc bởi bước evaluate offline sau khi inference kết thúc.

Đây là tập đã xem/phân tích trước đó, không phải holdout doanh nghiệp mới. Run mới bao gồm cả grounding/router fixes trước đó, context/tools/probe và KV H200 lớn hơn run cũ; **không tách được đóng góp nhân quả của từng thay đổi**. Không lấy PA 0.60 làm bằng chứng khả năng tổng quát sang doanh nghiệp chưa gặp.

## Đường chạy và độ ổn định

| Đường | Đúng | Sai | Abstain |
|---|---:|---:|---:|
| Fast | 44 | 0 | 0 |
| Fast + code đối chiếu | 10 | 0 | 0 |
| Code | 15 | 9 | 16 |
| Lỗi handler/runner, không giữ được flow log | 0 | 0 | 6 |

Không có infrastructure failure. Có **6 lỗi `NoneType.get`** và chúng đã trở thành abstain; không được coi cả 100 câu đều chạy sạch. Tổng 22 abstain đã bao gồm 6 câu lỗi này.

VRAM peak theo process family: coder **29.185546875 GiB**, verifier **17.255859375 GiB**, dưới trần 30 GiB. KV H200 giữ 11/8 GiB; workers/inflight/sequences 6, context 32768/prefill 2048. Không sửa cấu hình Colab. Stop/cleanup xác nhận coder/verifier stopped và không còn session key.

## Ba hướng mới thực sự hoạt động đến đâu?

| Thành phần | Số thật / nhận xét |
|---|---|
| Probe model calls | **50**; không thinking, không response bị length |
| Probe hoàn tất | **34** câu, **98** checks |
| Probe unavailable | **16** câu, cùng lỗi `This probe requires one column` |
| Checks được model đề xuất | **138**: date_bounds 26, find_values 59, describe 53 |
| Probe key / join | **0 / 0** được yêu cầu; context có đo khóa/join sẵn nhưng chưa chứng minh model sử dụng đúng |
| Latency request probe | p50 **4.711 giây**, max **8.5 giây**; tổng chồng workers 241.547 giây |
| Latency dispatcher local | p50 **1 giây**, max **2.063 giây**; tổng 35.719 giây |
| Checked tools | **0 câu / 0 execution gọi `tools.*`**; không có audit công cụ trong 92 executions |
| Sinh code / verify | **92 / 41** calls; 4 code response bị length, 0 verify bị length |

Vì model không gọi checked tools, lần này **chưa kiểm chứng được hiệu quả thực tế của công cụ có hợp đồng trên model thật**. Thư viện và CPU tests đã có, nhưng prompt khuyến khích chưa đủ khiến model dùng API. Không gán mức tăng PA cho tools.

Probe hỏng do contract chưa đồng nhất: schema/prompt cho `columns` từ 1 đến 3 nói chung, nhưng validator chỉ cho một cột đối với `date_bounds`/`find_values`. Model có thể tạo plan đạt JSON schema rồi bị validator local bác. Không phải lỗi GPU hay model server.

## Sáu lỗi runner: đã biết gì, chưa biết gì?

Sáu log chỉ còn lỗi ngoài cùng và `seconds=0`, không có events. Rebuild loader/views/profiler/sandbox/Agent trên CPU với cùng cache không tái hiện được; **chưa xác nhận được exception gốc của run**.

Đã tái hiện một đường lỗi chung bằng mock độc lập với dataset: `_fast_path` trả None; `_code_path` gặp exception; `Agent.solve` ghi error nhưng có thể trả `final=None`; `validate_prediction(None)` gây chính lỗi `NoneType.get`. Handler ở `business_job` sau đó chỉ ghi lỗi ngoài cùng cho phần batch còn lại, làm mất lỗi ban đầu. Evidence: `error_reproduction.json`. Không kết luận chắc chắn đây là trigger thật của cả sáu câu chỉ từ traceback bị mất.

## Những phần còn yếu và bước tiếp

9 câu sai thuộc công nợ (2), tồn kho (2), hàng chậm bán (2), giao hàng (1), tác động đổi giá (1), lợi nhuận (1). Nhóm công nợ chưa có câu đúng trong run này: 0 đúng / 2 sai / 4 abstain. Chưa phân tích chi tiết từng code sai trong báo cáo này.

Ưu tiên sửa tiếp theo, bằng regression synthetic và giữ GPU config:

1. Bảo đảm `Agent.solve` luôn trả prediction hợp lệ khi lỗi; giữ traceback/stage gốc trong runner và tránh biến lỗi một câu thành lỗi các câu còn lại của business.
2. Đồng bộ schema/prompt/validator probe theo từng op, để JSON hợp lệ không bị bác chỉ vì số cột.
3. Làm cơ chế lựa chọn/binding checked tools rõ hơn; đo số lần gọi và audit thật, không chỉ thêm hướng dẫn. Chỉ dispatch khi đủ căn cứ runtime, không cưỡng ép vào dữ liệu thiếu/grain không chắc.

Không sửa inference trong hoặc sau run này để giữ nguyên nguồn của điểm đã đo. Không tự chạy thêm một vòng GPU nữa.

## Artifact local

- `report.json`, `submission.jsonl`, 100 file `logs/*.json`, `run_status.json`.
- `run_snapshot.json`, `analysis_summary.json`, `feature_audit.json`, `error_reproduction.json`.
- `server_logs/`: warmup, VRAM guard, model logs; `debug_bundle.zip` đã xuất.
- `validation/h200_context_tools_probe100_console.log`, `validation/h200_context_tools_probe100_acceptance.json`.
- Công cụ phân tích offline: `tools/analyze_service_run.py`, `tools/analyze_probe_run.py`.

Debug bundle có source, câu hỏi và reasoning; chỉ giữ local như quy định hiện tại.
