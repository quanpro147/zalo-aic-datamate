# Business-disjoint splits v1

Split cố định từ `data_raw/train`: 18 doanh nghiệp train, 6 validation và 6 test nội bộ. Ba split dùng chung dữ liệu bảng tại `data_raw/train/data`; thư mục này chỉ chứa câu hỏi, đáp án offline, rulebook, calendar và manifest nên không nhân bản database lớn.

| Split | Câu | Mục đích |
|---|---:|---|
| `train` | 1815 | Sinh và lọc 200 training records pilot; không dùng toàn bộ câu làm SFT trực tiếp |
| `validation` | 631 | Chạy baseline, chọn context/checkpoint/threshold |
| `test` | 554 | Ban đầu dự kiến khóa kín; gold đã được mở khi audit extended-fast theo yêu cầu ngày 07/11/2026, nay chỉ dùng làm regression |

Business ID và phân bố nhãn nằm trong `manifest.json`. Split không trùng question ID hoặc business ID. Có 212 normalized template xuất hiện ở nhiều split trên tổng 2283 template; đây là giới hạn đã ghi nhận, không phải holdout template hoàn toàn mới.

`answers.jsonl` chỉ dành cho tạo dữ liệu train hoặc evaluate offline. Không truyền file này vào prompt, context, retrieval index hay inference. Khi chạy agent, dùng `--split_dir training/splits_v1/validation` và `--data_dir data_raw/train/data`.

Tạo lại ở đường dẫn mới bằng:

```powershell
python khoa/tools/build_business_splits.py --out <new-directory>
```

Script từ chối ghi đè và log tiến độ theo dạng `[đã xử lý/tổng]`.

CPU routing hiện tại đã được tách tiếp tại `training/extended_fast_v1`: validation còn 460 câu và train còn 1319 câu cần model. Test được lưu riêng tại `training/extended_fast_test_v1`, còn 405 câu cần model. Dùng residual thay vì đưa toàn bộ split qua GPU.
