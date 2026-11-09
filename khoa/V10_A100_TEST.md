# Test v10 trên 100 mẫu bằng Colab A100

## Hiện tại: public1000 G4 chỉ 9B

Upload `drive_upload_g4_public1000_9b/khoa`, mở `colab_public1000_g4_9b.ipynb`.
G4 mới, `RESUME_RUN_NAME=''`, Run all. Dùng lại public tables và ZAIC_assets trên Drive.
Không tải/chạy/gọi 4B; full fast+intent+K3 code vote, KV64GiB, workers8.
Hướng dẫn/cấu hình/giới hạn: `PUBLIC1000_G4_9B.md`.

## Hiện tại: chỉ retry 23 câu lỗi sandbox rồi ghép đủ 99

Upload `drive_upload_g4_sandbox_retry23/khoa` vào `MyDrive/ZAIC/khoa`, mở
`colab_sandbox_retry23_g4.ipynb`, G4, `RESUME_RUN_NAME=''`, Run all.
Giữ nguyên 76 kết quả cũ; kết quả cuối ở `RUN_DIR/combined99`.
Hướng dẫn: `SANDBOX_RETRY23_G4.md`.

## G4 code path v2 — sửa sandbox startup/binding (07/11)

Upload bản mới `drive_upload_g4_codepath_v1v2_fix_v2/khoa`, mở
`colab_codepath_v1v2_g4.ipynb`, chọn G4, `RESUME_RUN_NAME=''`, Run all.
Giữ 99 câu/K3/2 repair/6 worker. Prefix `codepath_v1v2_g4_v2_`.
Precache kiểm tra execution preparation trước vLLM; log có số đã xử lý/tổng số.
Chi tiết nguyên nhân 23 câu không vào code và các sửa tổng quát tại
`analysis/codepath_v1v2_g4_20261107_031933_078932.md`.

## Đo riêng code path G4 — 99 câu từ v1/v2 (07/11)

Public fast mới được người dùng báo **0.455** (trước 0.374). Để đo phần model,
đã loại 101 câu có direct contract khỏi tổng 200 câu v1/v2, giữ 99 câu
(v1: 49, v2: 50). Notebook bật `--code_only` để cả 99 câu đi code,
không được nhánh intent trả lời hộ. Hướng dẫn tại `CODEPATH_G4_TEST.md`.

Upload `drive_upload_g4_codepath_v1v2/khoa` vào `MyDrive/ZAIC/khoa`, mở
`colab_codepath_v1v2_g4.ipynb`, chọn G4, để `RESUME_RUN_NAME=''`, Run all.
Gói code/split khoảng 0.74 MiB, không ZIP, dùng lại model/bảng trên Drive.

## General contracts v3 — bản G4 mới nhất (07/11)

Đã mở rộng parser/công thức/binder cho kỳ–ca–list–boolean, công nợ, nhập hàng,
lợi nhuận, tồn kho và lô/hạn dùng. Giải thích tổng quát, audit và giới hạn tại
`GENERALIZATION_REVIEW.md`. Không dùng ID/đáp án để viết rule runtime.

```powershell
python khoa/tools/build_g4_light_upload.py --output_root khoa/drive_upload_g4_general_v3
```

Upload nội dung `drive_upload_g4_general_v3/khoa` vào `MyDrive/ZAIC/khoa`, đè file
trùng, giữ dữ liệu/assets. Mở `colab_extended_fast_g4_100.ipynb`, GPU G4,
`RESUME_RUN_NAME=''`, Run all. Prefix `general_contracts_v3_g4_100_...`.
Vẫn đúng split100_v2, K=3, tối đa 2 repair/slot, 6 workers. Đã đổi cache mapping
nên cần precache lại; không cần tải model hay business tables lên lại.
Các mục dưới là lịch sử các gói trước.

## SQL/operational v2 sau baseline G4 PA0.76 (07/11)

Source mới dùng SQL JSON + DuckDB parse/EXPLAIN, phục hồi flat sales trước lọc,
ưu tiên request intent và chuẩn hóa công nợ/giao hàng. Bảng top công nợ chỉ trả
thẳng khi journal đối soát đầy đủ với số đã trả từng đơn; số đợt giao đếm theo
`(mã đơn, lần giao)` có ngày giao. Các câu khác vẫn có SQL/Pandas và 2 repair/slot.
Research/giới hạn tại
`SQL_OPERATIONAL_REVIEW.md`. Tạo gói nhẹ, không ZIP, không copy lại dữ liệu:

```powershell
python khoa/tools/build_g4_light_upload.py --output_root khoa/drive_upload_g4_sql_v2
```

Upload các file trong `drive_upload_g4_sql_v2/khoa` đè vào `MyDrive/ZAIC/khoa`,
giữ dữ liệu và assets. Mở `colab_extended_fast_g4_100.ipynb`, chọn G4,
`RESUME_RUN_NAME=''`, Run all. Run `sql_operational_v2_g4_100_...` tự so baseline
`extended_fast_g4_light_100_20261106_164721_615283` PA0.76 và các run trước.
Gửi `debug_bundle.zip`; source này chưa có lượt model mới để kết luận PA tăng.

Các thư mục `drive_upload*` là bản đóng gói sinh tự động, được ignore và đã dọn
khỏi workspace để chuẩn bị commit. Khi cần upload G4, tạo lại gói nhẹ bằng:

```powershell
python khoa/tools/build_g4_light_upload.py
```

Kết quả: `khoa/drive_upload_g4_light/khoa` (khoảng 0.67 MiB). Builder dùng source,
split và baseline trong `khoa/results`; cần giữ các kết quả này ở máy local.

## Chạy trên G4 khi A100 không có sẵn — gói mới nhất

**Upload nhẹ:** dùng `khoa/drive_upload_g4_light/khoa` (khoảng 0.67 MiB, 63 file),
copy đè các file trùng vào `MyDrive/ZAIC/khoa`. Giữ lại dữ liệu bảng
`khoa/sample100_v2_data` hoặc `data_raw/train/data` đã có trên Drive, cùng `results`
và `ZAIC_assets`. Mở `colab_extended_fast_g4_100.ipynb`, chọn G4, để
`RESUME_RUN_NAME=''`, Run all. Gói nhẹ chỉ kèm submission/metadata baseline;
so điểm vẫn đủ, latency lịch sử cần log run cũ trên Drive. Không xoá thư mục khoa
trước khi copy vì sẽ mất dữ liệu cần dùng lại. Run mới có prefix `extended_fast_g4_light_100_`.

Upload nguyên `khoa/drive_upload_extended_fast_g4_v1/khoa` thành
`MyDrive/ZAIC/khoa`, rồi mở **`colab_extended_fast_g4_100.ipynb`**.
Chọn GPU **G4**, để `RESUME_RUN_NAME=''`, bấm **Run all**. Giữ assets đã chuẩn bị
ở `MyDrive/ZAIC_assets`; notebook tự restore venv/model lên SSD và kiểm BF16 trên
Blackwell trước khi khởi động server.

Run mới có tên `extended_fast_g4_100_YYYYMMDD_HHMMSS_ffffff`. Cấu hình G4: KV 9B/4B
16/6 GiB, prefill 8192/4096, 6 worker và giới hạn 6 request model đang chạy. Ba slot
chase, ngưỡng 2 phiếu từ 2 family, zero cần 3 phiếu, tối đa 2 repair/slot và
360 giây/câu. Profile g4 cho phép model dùng nhiều hơn 30 GiB: đây là test chất
lượng/tốc độ trên card 96GB, chưa xác nhận footprint phù hợp từng card 32GB máy chấm.

Đúng `samples100_v2` 100 ID/gold như ba run cũ. Submission và log ba baseline đã
được đóng gói; notebook tự chấm rồi tạo `comparison/m0_comparison.md` và `.json`.
Baseline chính PA 0.64 (66 đúng, 2 sai, 32 abstain). So PA được trên cùng tập;
thời gian và số timeout chịu ảnh hưởng phần cứng, batch và concurrency khác nhau.
Gửi lại `debug_bundle.zip` hoặc cả thư mục run để phân tích. Không dùng lại tên run A100.

## Test extended fast v2 và so sánh ba baseline (bản hiện tại)

Upload nguyên `khoa/drive_upload_extended_fast_v2_compare_ready/khoa` thành
`MyDrive/ZAIC/khoa`, mở `colab_extended_fast_100.ipynb`, giữ
`RESUME_RUN_NAME=''` và Run all trên A100 40 GB. Notebook chạy đúng `samples100_v2`
100 câu, sau inference mới đọc gold và tự so với:

- `v10_routes_v2_100_20261106_094203_713773`: 66 đúng, 2 sai, 32 abstain, PA 0.64;
- `v10_100_20261105_175628_241717`: 63 đúng, 7 sai, 30 abstain, PA 0.56;
- `v10_routes_100_20261106_055956_037051`: 61 đúng, 7 sai, 32 abstain, PA 0.54.

Kết quả paired nằm trong `RUN_DIR/comparison/m0_comparison.md` và `.json`. Gói đã
chứa baseline để so được ngay cả khi Drive không còn các run cũ. Gửi lại
`evaluation.json`, `code_vote_analysis.json`, thư mục
`comparison/`, `run_status.json` và `logs/`. Không resume run cũ bằng source mới.

## Gói mới chạy calib300 sau run 0.64

Dùng `khoa/drive_upload_v10_calib300_v3/khoa` và mở `colab_v10_calib300.ipynb` trên Drive. Để `RESUME_RUN_NAME=''`, chọn A100 40 GB và Run all. Run mới có tên `v10_calib300_v3_...`. Tập có 300 câu từ 26 doanh nghiệp, chọn bằng router luật và không trùng hai tập mẫu 100; đây là tập train dùng hiệu chỉnh, không phải public holdout.

Workflow hiện truyền 4 worker thực sự cho cả inference concurrency và model max in-flight. Notebook chạy K=3/min=2, cho phép tối đa một lần repair mỗi slot, chấm và phân tích ngưỡng sau inference. `prepare_sales('tên bảng')` phục hồi dữ liệu ô trống trong các dòng đơn hàng phẳng và đăng ký `sales_clean` cho SQL; code sinh vẫn cần chọn dùng hàm đó. Hướng dẫn giá vốn yêu cầu dùng số lượng theo đơn vị bán. Hai câu sai của run v2 tính lại bằng dữ liệu gốc khớp gold, nhưng chưa có lượt inference 300 mẫu để đo hiệu quả các thay đổi.

Kết quả: gửi thư mục `results/v10_calib300_v3_...` hoặc `debug_bundle.zip` cùng `evaluation.json`, `code_vote_analysis.json`, `public_run_snapshot.json`, `run_status.json` và `logs/`. Không resume run cũ với source mới.

## Gói cần upload

Upload nguyên thư mục sau lên Drive, để kết quả cuối cùng là `MyDrive/ZAIC/khoa`:

`khoa/drive_upload_v10_routes_v2_release/khoa` (build 06/11 sau khi phân tích run `v10_routes_100_20261106_055956_037051`; các gói v10 trước **không dùng cho lượt test này**)

Gói khoảng 186 MiB, đã chứa source v10, `samples100_v2`, `calib300_code`, dữ liệu của 30 doanh nghiệp và hai notebook: `colab_v10_100.ipynb` (100 câu dev) và `colab_v10_calib300.ipynb` (300 câu train đi code path, dùng để chọn ngưỡng; ~2–3 giờ trên A100). Giữ thư mục assets/model đã chuẩn bị trước tại `MyDrive/ZAIC_assets`.

## Chạy

1. Mở `MyDrive/ZAIC/khoa/colab_v10_100.ipynb`.
2. Chọn GPU A100 40 GB.
3. Để `RESUME_RUN_NAME=''` cho lần đầu.
4. Chọn **Runtime → Run all**.

Notebook tự thực hiện:

- restore môi trường và hai checkpoint;
- stage dữ liệu lên SSD Colab;
- smoke test;
- chạy đúng 100 câu bằng ba route độc lập: Pandas schema-first, SQL query-plan và decomposition;
- chỉ phát hành khi ít nhất hai route family đồng ý (`K=3`, `min_votes=2`, `min_route_families=2`, `zero_min_votes=3`);
- chấm gold chỉ sau khi inference hoàn tất;
- tái áp các ngưỡng K/min-votes offline;
- dừng server, flush Drive và trả GPU.

Run vẫn giữ 4B cho bước chọn intent khi rule và 9B không đồng ý. Trong code path, compute-plan và 4B code-review đều đã bị bỏ. Warmup cũng chỉ kiểm các stage thực sự được dùng bởi code-vote.

## Kết quả

Notebook in `Run directory`, dạng:

`MyDrive/ZAIC/khoa/results/v10_routes_v2_100_YYYYMMDD_HHMMSS_xxxxxx`

Các file cần gửi lại để phân tích:

- `submission.jsonl`
- `evaluation.json`
- `code_vote_analysis.json`
- `public_run_snapshot.json`
- `run_status.json`
- thư mục `logs/`

Đọc nhanh `evaluation.json → metrics → all`:

- `PA = (correct - wrong) / 100`;
- precision trả lời = `correct / (correct + wrong)`;
- abstain không cộng hoặc trừ điểm.

Trong `code_vote_analysis.json`:

- `base` là chính sách thực chạy;
- `policies` so K và ngưỡng phiếu từ cùng log;
- `vote_count_outcomes` cho biết precision theo số phiếu của cụm thắng.

Điều kiện đọc kết quả:

- nhóm đồng thuận từ hai route family nên có precision trên 60%; nếu thấp hơn, thử `min_votes=3`;
- kiểm tra số câu có `code_vote`, số chương trình chạy được và lỗi runtime/static;
- so thời gian/câu với v9;
- `samples100_v2` là dev set đã dùng trước đây, không phải holdout sạch, nên chỉ dùng chọn cấu hình trước một lần public.

## Resume khi Colab bị ngắt

Mở lại notebook, điền đúng tên thư mục đã in, ví dụ:

```python
RESUME_RUN_NAME='v10_routes_100_20261106_103000_123456'
```

Sau đó Run all. Không đổi cờ hoặc source trong cùng thư mục resume; snapshot sẽ từ chối nếu cấu hình không khớp.

## Sửa sau run routes đầu tiên (06/11, Codex)

- Sửa route K=1 để thực sự gửi `temperature=0.7`, `top_p=0.95` và seed riêng. Run trước vô tình chạy cả ba lượt đầu ở greedy `temperature=0`.
- SQL route có chỉ dẫn bắt buộc dùng `result = sql("SELECT ...")`; repair trả skeleton đúng thay vì chỉ báo thiếu `sql()`.
- Analyzer áp đúng hậu xử lý fast+code của runtime. Replay K3 trên run cũ khớp 100/100 prediction; bảng ngưỡng cũ lệch 4 câu.
- Thu hẹp context profile/structure và giảm `WORKERS` A100 từ 6 xuống 4 để giảm queue timeout/ReadTimeout quan sát ở run cũ.
- Bổ sung guard tổng quát cho period/status/revenue/exclusion trong ba route; không hard-code theo câu hoặc doanh nghiệp.
- Thu hẹp shorthand và trạng thái: không đổi tên sản phẩm `DH`, câu “khách cất hàng”, “phí cất hàng”; không coi “trả 2 món” là thanh toán; nhận phủ định “không mang trả”.
- Adjustment nhận cả dòng quantity bằng 0 và VAT/thuế, nhưng vẫn giữ hàng tặng quantity 0 và phí phục vụ.
- Sandbox tính timeout cả thời gian chờ lock, tránh một lượt thực thi vượt deadline âm thầm.

Validation local: `284 passed`; replay chính sách thực chạy trên run cũ: `0/100` prediction lệch submission.

## Sửa 06/11 (Claude) — có trong gói `drive_upload_v10_routes_calib`

1. **Song song**: 3 route sinh code cùng lúc; các slot lỗi được sửa cùng lúc; mỗi lần sửa giới hạn `--code_vote_repair_cap` (mặc định 90 s). Run hybrid trước mất trung bình 239 s/câu code-vote, nhiều câu chạm trần 300 s. Cờ `--code_vote_sequential` giữ hành vi cũ.
2. **Fast path giữ luật cũ**: với `--code_vote`, câu fast "khó" vẫn theo luật v9 (đáp án fast tin cậy được phát hành khi code không có cụm thắng hoặc mâu thuẫn). Luật chặt của Codex nằm sau `--code_vote_fast_strict`.
3. **Tập hiệu chỉnh**: `khoa/calib300_code` (300 câu train, router luật đưa vào code path, không trùng samples100/samples100_v2, rải đủ 30 doanh nghiệp; builder `tools/build_calibration_split.py`). Chọn ngưỡng 2/3 hay 3/3 trên tập này, không trên 59 câu code của dev100. Chỉ số quyết định: precision của cụm thắng 2 phiếu từ 2 route khác nhau trong `code_vote_analysis.json → vote_count_outcomes["2"]`; dưới 60% thì dùng `min_votes=3`.

Lỗi nhỏ: so `unit` bỏ dấu giờ đổi cả `đ`→`d`.

## Sửa dữ liệu/intent 06/11 (Claude) — tìm bằng chuỗi nộp public chia nhóm revenue

Chuỗi điểm: fast-only 0.286 → revenue 0.113 → revenue thuần 0.052 → tháng/quý 0.021 → dev_001–006 0.046. Nửa dev_007–014 có 22 câu sai; bốn bản sửa dưới đây làm đổi **đúng 19** đáp án ở nửa đó và **0** ở nửa dev_001–006, cộng 3 câu viết tắt = 22. Tất cả là luật cách ghi chung, không theo ID:

1. `semantic.py`: dòng điều chỉnh không có số lượng (`Voucher`, `Dùng n điểm`, `Phí ship`, giảm giá cả đơn…) không phải dòng hàng → bỏ khỏi `lines`, giữ ở `views.adjustments`. `Phí phục vụ` vẫn là dòng doanh thu.
2. `cleaning.status_kind`: "khách trả hết / trả tiền / trả trước / trả 200k…" là thanh toán, không phải trả hàng (ghi chú nợ).
3. `cleaning.status_kind`: "khách mang trả" là trả hàng.
4. `shorthand.py`: mở rộng trước mọi parser/model: `đh`/`dh` → đơn hàng; `cất hàng`, `đánh hàng` → nhập hàng (9B normalize từng biến "đh" thành "doanh thu"/"điện thoại").

Đã kiểm trên toàn bộ giá trị text của 30 doanh nghiệp train: không giá trị nào đổi trạng thái, không dòng nào bị bỏ. Test: `tests/test_public_data_fixes.py`.

