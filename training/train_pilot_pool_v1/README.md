# Train pilot pool v1 — 300 câu nguồn

Pool cố định để chạy pipeline9B và thu candidate, từ đó lọc khoảng 200 training records. Đây chưa phải 300 training records và chưa có chương trình nào được mặc định coi là đúng.

Nguồn là 1319 câu train residual sau khi loại `extended_fast`. Việc chọn không đọc output/log của model. Gold chỉ được dùng để đặt quota loại output; giá trị đáp án không ảnh hưởng selection.

| Output | Số câu |
|---|---:|
| number | 96 |
| percent | 50 |
| list | 45 |
| date | 40 |
| string | 30 |
| unanswerable | 39 |
| **Tổng** | **300** |

Pool bắt buộc giữ:

- toàn bộ 86 câu được rule SOP hiện tại đánh dấu hard;
- toàn bộ 39 câu unanswerable;
- toàn bộ câu của category có tối đa 12 dòng residual: import, inventory, price, profit, slow_mover và staff.

Phần còn lại được chọn bằng seed 20261107 và 100.000 lượt local search để cân bằng business, category và giảm template trùng. Kết quả phủ đủ 18 doanh nghiệp, mỗi doanh nghiệp 12–23 câu; có 294 normalized template và 6 dòng template lặp. Không trùng ID với validation hoặc test.

Residual không có `boolean` và `table`, vì toàn bộ 27 câu train thuộc hai output này đã được deterministic contract hiện tại giải đúng. Muốn huấn luyện hai output đó cho schema mới phải tạo fixture/synthetic có chương trình tham chiếu riêng, không kéo các câu direct vào code path chỉ để đủ quota.

Artifact:

- `questions.jsonl`, `answers.jsonl`, `rulebook.md`, `calendar.csv`: split chạy/evaluate offline;
- `selection.json`: stratum và lý do chọn từng ID;
- `manifest.json`: policy, hash, quota và phân bố.

Script tạo pool: `khoa/tools/build_train_pilot_pool.py`. Script từ chối ghi đè và in tiến độ `[đã xử lý/tổng]`.
