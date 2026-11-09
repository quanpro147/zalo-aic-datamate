# General contracts v3 — rà category và khả năng tổng quát (07/11/2026)

## Phạm vi thay đổi

Mục tiêu là sửa các lớp dữ liệu/phép tính dùng chung giữa ngành, không thêm đáp án
theo ID câu hoặc ID business. Không tuyên bố giải được mọi câu private. Thư viện
contract bổ sung cho fast path cũ; ngoài contract vẫn dùng ba route độc lập
Pandas/schema, SQL, decomposition, mỗi slot tối đa hai repair (ba lần sinh).

| Nhóm | Thay đổi dùng chung |
|---|---|
| Kỳ và tăng trưởng | Kỳ có tháng/năm tường minh làm anchor; “so với tháng trước đó” không lấy tháng trước của as-of. Đồng bộ parser, guard và time hints cho generator. |
| Ca | `compare_filters` biểu diễn riêng mẫu số; hỗ trợ cả sáng/chiều và chiều/sáng; list dùng `splits` theo thứ tự câu hỏi. |
| List, boolean | Giữ thứ tự kỳ/kênh/phương thức; bỏ tháng lặp trong phần giải thích; trend kiểm tra mọi cặp tháng liền nhau. |
| Đếm đơn đơn giản | Contract chỉ nhận câu nguyên nghĩa đếm toàn shop với một kỳ rõ ràng; không bỏ qua tên khách/nhân viên hoặc điều kiện lạ. |
| Huỷ/doanh thu | Huỷ không bao gồm trả hàng; mẫu số tỷ lệ huỷ là mọi đơn. Các trạng thái hoàn hàng đã nhận diện không còn làm audit coverage báo thiếu giả. |
| Sản phẩm/thuốc | Lọc theo SKU, bao gồm tên khác của cùng SKU; complement kê đơn giữ cả sản phẩm không thuộc nhóm loại bỏ. |
| Quy đổi | Bảng đơn vị có unit + factor dùng base unit của sản phẩm; hỗ trợ đường quy đổi nhiều cấp. Thiếu/mâu thuẫn không tự suy factor=1 cho đơn vị khác base. |
| Giá/hiệu ứng tăng giá | Lịch sử sắp theo ngày trước khi lấy giá liền trước; khi không có bảng lịch sử chỉ xác nhận từ giá base trên dòng bán, không dùng lời câu hỏi làm bằng chứng duy nhất. |
| Lãi gộp/ròng | Giá vốn nhân số lượng theo đơn vị bán; không nhân qty_base. Lãi ròng trừ mọi khoản chi, kể cả thay thiết bị. Thiếu cost/expense không thành 0. |
| Nhập hàng/NCC | Header/detail hoặc flat; không cộng header lặp theo dòng; giữ tổng phiếu riêng thành tiền dòng; bỏ cả phiếu huỷ; xác minh FK và đơn vị. |
| Nhập trừ bán | Đưa cả hai vế về base unit của cùng SKU, rồi đổi sang đơn vị được hỏi. |
| Hàng ế | So tập SKU đã bán trước kỳ với tập bán trong kỳ; nhận cả “không bán được” và “bán không được”, ghép khoảng ngày tường minh. |
| Tồn kho | Snapshot có ngày chứng minh bằng README, hoặc last balance của thẻ kho theo sản phẩm/kho. Không dùng snapshot hiện tại cho ngày quá khứ. |
| Giá trị tồn/hết hàng | Giá vốn base từ danh mục; chỉ hàng còn tồn. Hết hàng chỉ đếm hàng mua để bán, không yêu cầu có inventory cho dịch vụ/món chế biến. |
| Lô/hạn dùng | Tồn lô = nhập base − xuất bán + hàng thực trả; bỏ huỷ, kiểm tra grain và FK. Vốn lô dùng tồn còn lại và giá nhập chính lô quy về base. |
| Danh sách hạn dùng | Nhóm theo sản phẩm, lấy hạn sớm nhất của lô còn tồn trong khoảng, xếp hạn tăng dần rồi mã tăng dần. |
| Công nợ | Tổng, đếm khách, tuổi nợ, top bảng, nợ thêm/trả nợ. Khách lẻ nằm trong tổng nhưng ngoài đếm khách/top. Tuổi từ ngày đặt. Chỉ ghi nợ cho cashflow, không gộp trả góp. |
| Tên khách/thứ tự số | Tìm khách theo directory kể cả câu không có chữ “khách”; không mất bộ lọc. Chỉ dẫn thứ tự output cuối câu ưu tiên thứ tự nhắc phép tính đầu câu. |

## Nguồn dùng chung cho fast path và code

`general_metrics.py` bind `dm_purchase_headers`, `dm_purchase_lines`, `dm_expenses`,
`dm_inventory`, `dm_lots`; đi cùng `dm_sales`, `dm_orders`, `dm_lines` và các bảng
công nợ/giao hàng. Runtime chỉ đăng ký alias bind được, không ghi đè alias gốc.
Prompt lấy schema từ cùng binder; alias không bind được có lý do, không kết luận
nguồn vắng mặt. Coder có thể đọc bảng gốc để xử lý schema khác.

`candidate_metrics.propose_all` là policy chung của Agent và audit CPU. Một
primitive từ chối binding không chặn primitive khác; các rejection được ghi vào log.
`sales_composition.py` chỉ trả trực tiếp các composition với grain/date/status/join/
amount đầy đủ và guard phù hợp. Câu có entity/filter/grouping chưa biểu diễn được
giữ luồng intent/code.

Đã đổi cache loader/profiler và semantic BUILD để không dùng mapping/qty_base cũ.
Lần chạy mới cần precache lại; model assets và compile cache GPU vẫn dùng lại.

## Kiểm chứng và cách đọc số liệu

- Synthetic tests dùng ngành hardware, đồ uống/thực phẩm và dịch vụ: quy đổi nhiều
  cấp, unit lạ trong schema, thiếu factor, trùng khoá, lot return/cancel, header khác
  line total, cost sold/base, chi phí thiết bị, hai chiều so ca, thứ tự cashflow.
- Audit v1: `analysis/general_train3000_v1.json`: 255 candidate đúng, 0 sai.
- Audit v2: `analysis/general_train3000_v2.json`: 710 đúng/23 sai. Lỗi là anchor tháng
  trước ở đầu câu (19), tên dòng bán khác cùng SKU (1), mất tên khách (1), thứ tự
  danh sách hạn dùng (2). Giữ báo cáo lỗi để reviewer xem; đã sửa nguyên nhân và
  thêm regression thay vì blacklist ID.
- Audit v3: `analysis/general_train3000_v3.json`: 758 đúng/1 sai. Lỗi còn lại là
  `mua chiuj` làm parser lấy cụm “nợ thêm” cuối câu để đảo sai thứ tự cashflow.
  Đã chuẩn hoá typo và ưu tiên chỉ dẫn thứ tự output sau “hai số/theo thứ tự”.
- Audit v4: `analysis/general_train3000_v4.json`: **760 đúng, 0 sai, 0 lỗi business**.
  Có 23/23 boolean, 19/19 table, 182 growth doanh thu, 139 tỷ lệ huỷ; đây là phần
  contract được nhận, không phải toàn bộ 3000 câu hay điểm của hệ thống LLM.
- Audit v5: `analysis/general_train3000_v5.json`: **773 đúng, 0 sai**, sau khi kiểm
  tra quantity theo đúng SKU được hỏi thay vì từ chối vì unit của sản phẩm khác.
- Audit cuối: `analysis/general_train3000_v6.json`: **816 candidate đúng, 0 sai,
  0 lỗi business trên 3000 câu/30 business**, thuộc 31 metric/operation. Các câu
  không được thư viện này nhận vẫn đi fast intent/code; không tính thành sai/đúng
  trong con số 816. So với bản operational đầu 193 candidate, tăng thêm 623.
- Toàn suite bản cuối: **358 passed**, 5 warnings. Gói không ZIP hiện tại 71 file,
  khoảng **0,752 MiB**; không chứa model, business tables hoặc log GPU cũ.
- Các lượt audit đọc gold SAU khi sinh xong candidate; runtime không đọc gold.
  Đây là development trên training, không phải holdout hay điểm tổng thể.
- `tools/audit_direct_routes.py` chạy qua `Agent.solve` với mọi model call bị cấm,
  để kiểm tra contract thật sự trả ra mà không mắc ở code-vote. Không gọi GPU.
- `analysis/general_direct_dev100_v4.json`: **50/50 đúng, 0 model events**. Trong
  50 câu này, baseline G4 cũ có 28 đúng, 20 abstain, 2 sai. Cả 20 abstain và 2 sai
  đều được tính lại đúng từ dữ liệu, không đọc đáp án khi inference. 50 câu còn
  lại chưa chạy lại model; không suy ra điểm toàn pipeline hoặc private từ số này.

## Giới hạn còn giữ có chủ đích

Snapshot không thể tự dựng inventory quá khứ; cột trả lô cộng dồn không dựng được
return history. Thẻ kho trùng timestamp cùng sản phẩm/kho cần chronology rõ.
Schema thiếu/không duy nhất, cost NULL, unit không có đường đổi, filter riêng chưa
được biểu diễn phải dùng code hoặc từ chối; không coi thiếu là 0/unanswerable.
Các thuộc tính/industry mới ở private cần được bind từ nguồn thực tế. Nhóm đã qua
training không chứng minh mọi cách diễn đạt hoặc schema mới đều được bao phủ.

## Chạy G4 trên đúng 100 mẫu v2

```powershell
python khoa/tools/build_g4_light_upload.py --output_root khoa/drive_upload_g4_general_v3
```

Copy nội dung `drive_upload_g4_general_v3/khoa` đè vào `MyDrive/ZAIC/khoa`, giữ
bảng dữ liệu và `ZAIC_assets`, không cần ZIP. Mở `colab_extended_fast_g4_100.ipynb`,
GPU G4, `RESUME_RUN_NAME=''`, Run all. Prefix `general_contracts_v3_g4_100_...`;
so paired với baseline PA0.76 và ba run cũ. K=3, 6 workers, 2 repair/slot được giữ.
