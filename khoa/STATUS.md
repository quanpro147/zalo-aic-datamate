# STATUS — DataMate

Cập nhật 2026-11-02. Code và artifacts mới nằm trong khoa/. Không sửa README.md gốc hoặc data_raw/.

## Đã triển khai

- Loader/cleaning/helpers từ phiên trước được giữ lại. Cache v11 nhận diện mã đơn tên `Mã giao dịch`.
- Đã sửa biz_124: loại 1.188 dòng xuất trùng; doanh thu tháng 5/2025 = 346.554.700 và tháng 7/2025 = 328.957.800, khớp các giá trị train ghi trong bàn giao.
- Profiler có cache: nguồn file/sheet, số dòng, schema, khoảng ngày, mẫu/giá trị phân loại, status mapping, README và mentions; giới hạn context cho schema lớn.
- SOP v1 phân loại câu/độ khó và gợi ý kiểu; chuẩn hoá nhiều mốc ngày/tháng/quý/tuần/Tết. Rulebook runtime luôn ưu tiên hơn SOP/helpers.
- Local vLLM client + launcher hai server Qwen3.5-9B/4B; backend mock phục vụ kiểm tra luồng.
- Sandbox process timeout, trạng thái riêng từng lần; Windows spawn, Linux persistent worker + fork (nhánh Linux chưa chạy trên máy này).
- Agent: planner → 4B duyệt plan → coder → execution → 4B verifier. Runtime error được sửa; code đã chạy chỉ sửa khi verifier yêu cầu fix. Mặc định 1 lần đầu + tối đa 5 lượt thêm, tính cả ứng viên B. CHASE chỉ bật cho câu khó/sanity check/verifier không chấp thuận; selector so evidence.
- run.py: concurrency theo doanh nghiệp, submission tăng dần + fsync, logs từng câu, resume có fingerprint input/cấu hình, giới hạn từng câu và toàn phiên.
- evaluate.py: PA, kiểu nghiêm ngặt, alias, list có thứ tự, table không theo thứ tự dòng, đổi thứ tự cột theo tên hoặc fallback vị trí.
- samples100/: 100 mẫu train, seed 2026, đủ 30 doanh nghiệp và 8 kiểu đáp án; không copy business data.
- colab_run.ipynb, requirements CPU/GPU, start_servers.py, predict.sh và hướng dẫn khoa/README.md.

## Kết quả đã kiểm chứng local

- 14 unittest PASS: scoring/alias/format, mốc thời gian, profiler, mã giao dịch/dedupe, few-shot code thực thi, routing/verifier, isolation, timeout, resume phục hồi dòng ghi dở và giới hạn thời gian toàn phiên.
- Bộ kiểm chứng train lọc câu được hỗ trợ rõ ràng: 18 revenue + 13 tỉ lệ huỷ + 2 trung bình đơn = 33/33 khớp. Xem validation/train_helpers.json. Bộ lọc cũ tạo nhiều mismatch giả do nhận nhầm câu theo mặt hàng/đa kỳ; đã thay bộ lọc chặt.
- Bộ 100 mẫu: chạy hết với mock, 100 log/submission, 200 lần execution không lỗi. PA=0 vì mock chủ động abstain; không phải điểm Qwen. Xem results/mock/report.json.
- Gợi ý kiểu bằng từ khoá: 91,8667% trên 3.000 câu train, gồm cả unanswerable mà từ khoá không thể quyết định. Xem validation/type_hints.json. Đây không phải accuracy giải bài.
- Kiểm tra trực tiếp biz_124: validation/biz124_fix.json.

## Chưa kiểm chứng / cần tiếp tục trên GPU

1. Mở colab_run.ipynb trên A100, tải đúng hai checkpoint rồi chạy samples100 với backend vllm. Máy local không chạy model thật.
2. Kiểm tra tương thích phiên bản vLLM/CUDA, VRAM/context, tốc độ và seed qua chạy lại. Ghi pip freeze và phiên bản/hash checkpoint.
3. Xem lỗi Qwen theo nhóm; bổ sung SOP và lời giải đã kiểm chứng cho top-k/quy đổi đơn vị, công nợ, tồn, giá nhập, tăng giá, Tết, lãi và luật ngành. Hiện chưa có kiểm chứng train bao trùm các nhóm đó.
4. Confidence verifier hiện chưa hiệu chỉnh; cần đo trên train/holdout trước quyết định abstain và benchmark public.
5. Chưa build Docker chứa trọng số, chưa chạy thử offline/data read-only trên Linux/2×5090. predict.sh mới là entrypoint đã chuẩn bị; chưa phải artifact nộp hoàn chỉnh.
6. Chưa xác minh độc lập model license/ngày công bố/tổng tham số ngoài thông tin handoff; kiểm tra trước nộp.

## Lệnh chính

Xem khoa/README.md. Điểm vào chạy GPU là khoa/colab_run.ipynb; log được lưu cạnh submission trong logs/.
