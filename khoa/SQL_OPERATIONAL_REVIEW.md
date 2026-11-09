# SQL và nghiệp vụ sau run G4 PA0.76

Ngày review: 07/11/2026. Baseline: `extended_fast_g4_light_100_20261106_164721_615283`.
Phạm vi: cùng 100 câu v2, kiểm toàn bộ output training, sửa lỗi dữ liệu/SQL/lịch model,
thêm candidate cho những nghiệp vụ chưa trả được. Chưa có PA model mới sau các sửa đổi.

## Độ phủ output

| Output | Train3000 | Dev100 v2 | Kết quả baseline dev100 |
|---|---:|---:|---|
| number | 1884 | 55 | 46 đúng, 2 sai, 7 abstain |
| percent | 578 | 19 | 12 đúng, 7 abstain |
| string | 88 | 3 | 3 đúng |
| list | 193 | 6 | 4 đúng, 2 abstain |
| unanswerable | 70 | 6 | 6 đúng |
| date | 145 | 5 | 5 đúng |
| table | 19 | 3 | 3 abstain |
| boolean | 23 | 3 | 2 đúng, 1 abstain |

Dev100 có đủ 8 output, nhưng mỗi kiểu bao gồm nhiều nghiệp vụ. Ba câu table đều là
top-k công nợ; đủ output type không chứng minh đủ kiểu schema/công thức. Calib300 cũ
không có boolean. Giữ nguyên dev100 để so paired, dùng thêm train3000 và fixture
synthetic để kiểm output/shape/grain; không đổi tập test theo những câu đã biết đáp án.

## Người ta làm SQL ra sao

- [CHASE-SQL](https://arxiv.org/abs/2410.01943): ba cách sinh SQL gồm divide-and-conquer,
  query-plan reasoning, synthetic examples theo câu hỏi; selector được fine-tune để
  so cặp. Ba candidate của họ đều là SQL; ba route Pandas/SQL/decomposition của repo
  chỉ lấy ý tưởng, không phải bản tái hiện nguyên paper.
- [XiYan-SQL](https://github.com/XGenerationLab/XiYan-SQL) và
  [paper](https://arxiv.org/abs/2411.08599): schema M-Schema và nhiều generator,
  gồm model đã train chuyên SQL. Đổi vài prompt của cùng 9B không tương đương ensemble
  các generator đã được train khác nhau.
- [DIN-SQL](https://arxiv.org/abs/2304.11015): schema linking, chia bài toán và
  self-correction. Áp dụng vào repo bằng schema runtime, chia phép tính trong CTE,
  và feedback lỗi DuckDB theo đúng attempt budget.
- [PICARD](https://arxiv.org/abs/2109.05093): dùng parser để từ chối token không hợp
  lệ ngay lúc giải mã. Repo này không triển khai PICARD. JSON schema chỉ giới hạn
  vỏ output; SQL vẫn cần parser/binder/thực thi và kiểm tra nghĩa nghiệp vụ.

Các cách trên giảm lỗi, không bảo đảm câu SQL chạy được là câu trả lời đúng. BIRD/Spider
chủ yếu cấp database quan hệ; data của repo còn có Excel continuation, alias, đơn vị
bán và bảng sự kiện. Phải sửa lớp chuẩn hóa trước, rồi mới đánh giá generator SQL.

## Những thay đổi đã triển khai

1. `sql_route.py`: wire schema `{query,type,rounding,reason}`; model sinh một SELECT/WITH,
   runtime tạo wrapper và chuyển result về đúng number/percent/string/date/boolean/list/table.
   Scalar phải 1 hàng × 1 cột; list phải một hàng hoặc một cột theo đúng thứ tự;
   table giữ entity label đầu tiên; NULL không tự thành 0. Unanswerable và abstain
   cần reason, không được kèm query. Wrapper Python cũ chỉ giữ để replay log cũ.
2. SQL dùng system/task riêng, không nhận ví dụ/API Python. Sandbox dùng DuckDB parse,
   chỉ nhận một SELECT/WITH và chạy EXPLAIN để bind schema trước khi fetch. Lỗi được
   đưa vào repair hiện có, không thêm slot hay vượt quá 1 lượt đầu + 2 repair.
3. Primary flat sales được phục hồi ô trống trước mọi code lọc ngày/trạng thái. Dữ liệu
   gốc không bị ghi đè. `dm_orders`, `dm_lines`, `dm_sales` là alias canonical sau audit;
   `dm_sales.is_valid_sale` loại cả đơn huỷ/trả, `is_prescription` hỗ trợ phép loại trừ.
4. Parser phân biệt “các mặt hàng còn lại” sau loại thuốc kê đơn với tồn kho; guard
   từ chối intent đảo ngược exclusion. Hai câu sai cũ tính lại qua metric đã khớp gold:
   238810400 và 269053100. Đây là tính lại CPU, không phải score của model mới.
5. Status cancellation khớp nguyên từ: `huy` không còn trúng substring trong `chuyen`.
   Đổi profile cache version, semantic BUILD phụ thuộc cả cleaning/helpers để tránh
   dùng trạng thái cũ sau khi sửa source.
6. Giữ trần HTTP inflight, dành một slot cho normalize/intent/verifier và ưu tiên
   những request này. Ghi `queue_seconds` để lần chạy sau kiểm tra có giảm nghẽn không.
7. Plan của chase nằm trong generator (comments/CTEs), bỏ ba request plan riêng vốn
   có 132/174 lỗi ở run cũ. Đây là lựa chọn tiết kiệm budget của hệ thống hiện tại,
   không phải tuyên bố đã sao chép nguyên CHASE-SQL.
8. `operational_metrics.py`: candidate top-k công nợ từ header tổng phải trả và phiếu thu
   theo ngày; clip dư dương từng đơn trước group khách, giữ trả hàng, bỏ huỷ/COD/sàn.
   Candidate thu nợ chỉ lấy khoản trả sau ngày mua; cặp nợ thêm/trả nợ giữ thứ tự câu hỏi.
   Đợt giao có grain `(mã đơn, lần giao)`, đếm ngày giao, không dùng số dòng chi tiết.
   Thu nợ/cặp nợ thêm-trả nợ vẫn cần code-vote. Bản v2 có deterministic contract
   riêng cho bảng top công nợ và số đợt giao như ghi dưới đây.

## Bổ sung v2: table và delivery (07/11)

- Bản nhận diện trước chỉ phủ 6/19 câu table và 5/16 câu đếm đợt giao trong train.
  Mở rộng cách hỏi "N khách nào đang nợ nhiều nhất", "cho bảng N khách", "mấy đợt
  hàng", "chở giao ... cho khách", cùng lỗi gõ `nhìu/nhiu`, `nowj`. Không mở rộng
  thành bỏ qua các bộ lọc khách/nhân viên/khu vực hoặc yêu cầu theo từng ngày.
- Tách khóa phiếu thu khỏi khóa hóa đơn bằng kiểm tra FK trước: `Mã GD` có thể là
  mã phiếu, còn `Mã giao dịch` lại là mã đơn. Khắc phục binder của các schema này.
- Journal có đủ receipt ID duy nhất, FK hợp lệ, số tiền/ngày hợp lệ, không có khoản
  thu trước ngày mua; nếu có số đã trả tại header thì toàn bộ tổng thu mỗi hóa đơn
  phải đối soát đúng. Lệch hoặc thiếu phiếu thu sẽ từ chối contract.
- Bảng top công nợ được trả trực tiếp chỉ khi journal đã đối soát. Snapshot vẫn lọc
  cả ngày đặt và ngày thu đến cutoff, giữ đơn trả hàng, loại huỷ/COD/sàn, clip dư
  dương từng đơn trước cộng khách, tie theo mã, tiền JSON number, đúng hai cột.
- Delivery contract dùng đúng bảng giao và ngày giao, loại dòng hàng trùng theo
  `(mã đơn, lần giao)`; từ chối khóa thiếu hoặc cùng đợt có ngày mâu thuẫn. Không
  loại đợt chỉ vì hóa đơn sau đó bị trả. Contract phù hợp được trả thẳng, không
  còn phải chờ generator sửa SQL rồi mới lấy được số đợt.
- Runtime lẫn prompt SQL/Pandas có `dm_debt_invoices`, `dm_debt_receipts`,
  `dm_delivery_events`, cùng schema và nguồn bind. Chỉ bind dữ liệu, không cung cấp
  đáp án tính sẵn cho generator. Alias có sẵn trong nguồn thì không ghi đè.
- Kiểm tra riêng qua `Agent.solve`: cả 3 bảng công nợ và câu delivery 737 của dev100
  đều đúng, không gọi LLM (0 events), không cần code-vote. Báo cáo
  `analysis/sql_operational_direct_dev100_v2.json`. Đây không phải điểm GPU mới.
- Audit cuối cùng `analysis/sql_operational_train3000_v5.json` chạy trên cả 3000
  câu/30 business: **193 candidate đúng, 0 sai, 0 lỗi business**, tăng từ 160.
  Table công nợ phủ **19/19**, đếm đợt giao **16/16**; thu nợ có 24 candidate đúng,
  cặp nợ thêm/trả nợ có 5. Gold chỉ mở sau generation. Đây là kiểm tra trên training
  dùng để phát triển, không phải holdout hay điểm tổng thể 3000 câu. Các loại bảng
  khác trong private vẫn dùng SQL/Pandas; không suy rộng 19/19 thành giải mọi bảng.

## Kiểm chứng và giới hạn

- `tests/test_sql_operational.py` thực thi DuckDB thật cho các output, NULL/shape,
  nhiều statement, continuation, queue reservation và ledger cutoff/COD/returns.
- Dev100 audit offline ban đầu: 20 candidate đúng, 0 sai; gồm 3 bảng công nợ,
  một delivery count, một repayment scalar, một debt pair. Báo cáo
  `analysis/sql_operational_dev100_v1.json`; không coi đây là kết quả end-to-end mới.
- Gold chỉ mở sau khi mọi candidate đã được tạo trong `tools/audit_extended_candidates.py`.
  Audit toàn bộ 3000 câu: lượt v2 có 160 đúng/1 sai do `ko` bắt nhầm tên Kova;
  đã thêm word boundaries và từ chối slow-mover nếu có sản phẩm cụ thể trong câu.
  Lượt xác nhận `analysis/sql_operational_train3000_v3.json`: **160 candidate đúng,
  0 sai, 0 lỗi business** trên 30 business. Đây là coverage 160/3000 của riêng thư
  viện candidate, không phải điểm toàn hệ thống hay holdout độc lập.
- Toàn suite sau sửa v2: **330 passed**, 5 pandas/date warnings. Các contract mới hỗ trợ
  metric/shape đã kiểm; chất lượng SQL/queue thực tế cần lượt G4 mới.
- Hạn dùng lô, inventory snapshot ở ngày quá khứ, schema không bind được duy nhất,
  và nguồn ledger không đầy đủ tiếp tục cần SQL/Pandas hoặc abstain. Không suy ra 0
  hay unanswerable chỉ vì binder hiện tại chưa hỗ trợ schema đó.

## Test G4 tiếp theo

Tạo gói code nhẹ, không copy lại dữ liệu, không nén ZIP:

```powershell
python khoa/tools/build_g4_light_upload.py --output_root khoa/drive_upload_g4_sql_v2
```

Copy file vào `MyDrive/ZAIC/khoa`, giữ dữ liệu/ZAIC_assets. Mở
`colab_extended_fast_g4_100.ipynb`, GPU G4, `RESUME_RUN_NAME=''`, Run all.
Run mới có prefix `sql_operational_v2_g4_100_`; so paired với baseline PA0.76 và ba
run trước. Xem SQL first/final execution rate, số timeout theo stage/queue_seconds,
table/list/boolean outcomes, wrong->correct và correct->wrong, rồi mới cân nhắc full public.
