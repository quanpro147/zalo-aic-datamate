# Chạy validation460 và train300 trong một phiên G4

Folder upload mới nhất: `khoa/drive_upload_g4_pilot760_v2/khoa`, khoảng **1.10 MiB**, không ZIP, không model và không bảng dữ liệu. Folder đã chứa split nhỏ, code runtime, notebook và công cụ phân tích.

## Sửa lỗi warmup ngày 08/11/2026

Run `pilot760_g4_9b_20261107_165207_203906` dừng ở kiểm tra code warmup: model sinh Python thiếu dấu đóng chuỗi; server9B đã nạp thành công và footprint81.97GiB dưới giới hạn88GiB. Traceback chưa đi đến inference validation/train.

Bản v2 làm rõ prompt fenced Python và thử lại riêng stage có output không hợp lệ tối đa2 lần, trong timeout ban đầu. `warmup.json` giữ đủ response/error/attempts. Request/CUDA errors vẫn fail ngay; output vẫn sai sau3 lần cũng fail, không bỏ qua kiểm tra.

Nếu Drive đã có gói v1, chỉ cần copy `warmup_servers.py` từ gói v2 ghi đè `MyDrive/ZAIC/khoa/warmup_servers.py`, mở notebook cũ và đặt:

```python
RESUME_RUN_NAME='pilot760_g4_9b_20261107_165207_203906'
```

Run này dừng trước inference nên thay file warmup không đổi các input/source được khóa của bài giải. Dùng runtimeG4 mới rồi Run all. Compile cache đã lưu sẽ được restore nếu key tương thích. Không cần upload lại model hoặc tables. Nếu warmup tiếp tục lỗi, giữ `server_logs/warmup.json` để xem response và finish_reason thật.

## Cách upload và chạy

1. Copy/merge folder `khoa` vào `MyDrive/ZAIC/khoa`, ghi đè các source trùng tên.
2. Giữ nguyên `MyDrive/ZAIC_assets` và bảng tại `MyDrive/ZAIC/data_raw/train/data/biz_...`.
3. Mở `colab_pilot760_g4_9b.ipynb` từ Drive, chọn G4 96GB và runtime mới.
4. Để `RESUME_RUN_NAME=''`, chạy toàn bộ notebook.
5. Nếu runtime bị ngắt, lấy tên `pilot760_g4_9b_...` đã in, điền vào `RESUME_RUN_NAME`, kết nối G4 mới và Run all lại.

Không upload `training/` riêng: các split cần thiết đã nằm trong `khoa/pilot760`. Không cần chạy prepare assets lại nếu `ZAIC_assets` hiện tại vẫn tương thích. Không copy model hoặc database vào folder upload.

## Luồng thực thi

Notebook stage đúng 24 doanh nghiệp lên SSD bằng tối đa 4 luồng copy, sau đó precache tất cả một lần. Nó restore duy nhất Qwen3.5-9B, khởi động một vLLM server và chạy tuần tự:

1. **Validation residual 460:** full flow hiện tại gồm rule intent, intent9B, fast metric và K3 code vote khi cần. Đây là baseline để so LoRA sau này.
2. **Train pilot 300:** bật `code_only`, nên mọi câu đều thử ba family `decomposition`, `sql_plan`, `pandas_schema`; slot lỗi được sửa tối đa 2 lần.

Hai process không chạy song song vì mỗi process tự cho phép 8 request in-flight; chạy đồng thời sẽ vượt tải đã kiểm chứng và làm latency/timeout khó so sánh. Chạy tuần tự vẫn giữ server hoạt động liên tục và chỉ trả chi phí restore/start/warmup một lần.

## Cấu hình compute

| Tham số | Giá trị |
|---|---:|
| Model | Chỉ 9B BF16 |
| Context | 32768 |
| KV cache | 64 GiB |
| Question workers / model in-flight | 8 / 8 |
| max_num_seqs / prefill | 12 / 8192 |
| Code slots | 3 family, sinh song song trong từng batch |
| Repair | tối đa 2/slot, cap 90 giây/lượt |
| Per-question budget | 360 giây |
| Shared inference guard | 25.200 giây (7 giờ) |

Guard 7 giờ không đặt trước hoặc tiêu thêm compute unit; workflow dừng ngay khi hai pha hoàn thành. Cấu hình 8 worker là profile đã chạy thành công public1000 trong khoảng 4 giờ 53 phút inference và peak khoảng 84.4 GiB. Pilot760 có nhiều câu code hơn theo tỷ lệ, nên chỉ nên xem khoảng 4–6 giờ là ước lượng, không phải cam kết.

Notebook bỏ smoke inference riêng vì `start_servers` đã warmup JSON/code path và precache đã chạy execution check cho 24 doanh nghiệp. Việc này tránh giải lặp ba câu. Compile cache vẫn được lưu để lần resume/run sau không biên dịch lại nếu GPU/profile/model revision khớp.

## Kết quả

Run nằm tại:

`MyDrive/ZAIC/khoa/results/pilot760_g4_9b_<timestamp>`

Các file quan trọng:

- `analysis/pilot760_analysis.json`: điểm 460 residual và toàn bộ chẩn đoán;
- `analysis/validation_full631_evaluation.json`: điểm đủ 631 sau khi ghép 171 direct đúng;
- `train/evaluation.json`: final output trên pool300, chỉ mang tính chẩn đoán do train chạy code_only;
- `analysis/pilot760_analysis.json`: PA, precision/coverage, path, oracle candidate và kết quả từng family;
- `validation/logs` và `train/logs`: code, execution, repair và vote từng ID để lọc 200 training records.

Inference không đọc hoặc hash `answers.jsonl`; cả hai pha 760 câu hoàn tất và server được dừng trước khi công cụ phân tích mở gold. Folder kết quả không được nộp lên public leaderboard.
