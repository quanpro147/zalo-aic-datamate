# Mở rộng fast path: version 2

## Kết quả mới

Fast path nay có hai tầng. Candidate có `release_direct=true` chỉ được trả trước code path khi
đã chứng minh đủ metric contract; candidate khác vẫn cần code-vote. Bốn contract direct hiện có:

- `sales-price/base-unit@1`: giá bán tại đúng ngày, đúng sản phẩm catalog, quy từ đơn vị bán về
  đơn vị cơ bản; nhiều mức giá trong ngày thì từ chối.
- `price-event/two-window@1`: xác nhận đúng một lần tăng trong bảng lịch sử giá, rồi so hai cửa
  sổ lượng bán đơn vị cơ bản bằng nhau, bỏ đơn huỷ/trả và đòi đủ coverage.
- `purchase/weighted-unit-price@1`: bind duy nhất flat hoặc header-detail phiếu nhập, bỏ huỷ,
  đúng sản phẩm và đúng đơn vị nhập, tính bình quân gia quyền theo số lượng.
- `sales/previous-minus-period-products@1`: hàng ế là tập từng bán trước kỳ trừ tập bán trong kỳ.

Audit train-only `calib300` (không phải public estimate) tạo **57 candidate, 57 đúng, 0 sai**:
29 giá bán, 15 giá nhập bình quân, 6 hiệu ứng tăng giá, 6 hàng ế và 1 hàng lời nhất. Hàng lời
nhất vẫn cần code-vote vì mới có một quan sát. Báo cáo:
`analysis/extended_fast_calib300_v4.json`. Unit/regression test: `tests/test_extended_metrics.py`.

Các phép tính mới trong `datamate/extended_metrics.py` gồm: đếm hàng bán chậm, lãi gộp/ròng, tổng phiếu nhập, tổng dư nợ theo ngày và hiệu ứng tăng giá. Mỗi primitive dùng các cột đầu vào đã được bind rõ; caller chịu trách nhiệm chứng minh điều kiện nghiệp vụ, completeness và các bộ lọc. Primitive không tự chứng nhận dữ liệu là đầy đủ.

## Luồng thực sự đã nối

- Các mẫu câu hẹp về lãi theo tháng, hàng lời nhất và tổng tiền phiếu nhập vẫn tạo candidate cần
  code-vote. Bốn contract liệt kê trên có thể trả trực tiếp; gold không bao giờ được đọc lúc inference.
- `debt_total` và `price_effect` mới là primitive có kiểm tra dữ liệu, **chưa được tự động nối vào router**. Chưa có cơ sở an toàn để suy ra ledger/các khoản thanh toán đầy đủ hoặc lần tăng giá và đơn vị từ mọi schema. Các câu này tiếp tục đường code cũ.
- Tổng tiền nhập chỉ nhận bảng phiếu có đủ ID, ngày, tổng tiền và trạng thái nhận diện được; ID phải duy nhất. Bảng nhiều dòng trên một phiếu chưa được tự động gom.
- Lãi gộp dùng số lượng theo đơn vị bán nhân giá vốn; lãi ròng yêu cầu một sổ chi phí duy nhất có ngày và số tiền, không tự giả định số tiền thiếu là 0.
- Hàng bán chậm phải từng có bán trước kỳ và không bán trong kỳ; bỏ phí phục vụ; views phải vượt kiểm tra có sẵn và line join phải đầy đủ.

Chỉ nhận diện câu khớp mẫu hẹp, không suy ra bộ lọc sản phẩm/nhân viên/cửa hàng bị thiếu. Thiếu/mâu thuẫn rulebook hay thiếu dữ liệu quay lại router hiện hành. Kết quả candidate là giả thuyết cần kiểm chứng, không phải ước lượng điểm private.

## Kiểm chứng

- `tests/test_extended_metrics.py`: cutoff công nợ, ngày ranh giới, đơn vị giá vốn, phiếu trùng, mẫu số 0, rulebook và xác nhận vote.
- `tools/audit_extended_candidates.py` chạy độc lập trên split; `--answers` chỉ để đánh giá offline sau khi candidate đã tạo. Trên public không cung cấp `--answers`.
- Thiết kế tách measure/filter/time/grain tham khảo [MetricFlow metric semantics](https://github.com/dbt-labs/dbt/blob/main/crates/dbt-metricflow/docs/metric-semantics.md). Thực thể retail, lịch sử giá và KPI tham khảo [Databricks retail data model](https://github.com/databricks-industry-solutions/lakehouse-industry-data-models), [Open Retail Data Model](https://github.com/databricks-industry-solutions/open-retail-data-model), và [UN/CEFACT unit codes](https://unece.org/trade/uncefact/cl-recommendations). Các nguồn chỉ định hướng schema/contract, không được tải lúc inference và không ghi đè rulebook runtime. Không tự suy ra hệ số đóng gói.

## Chạy

G4 thay A100: dùng `drive_upload_extended_fast_g4_v1/khoa`, mở
`colab_extended_fast_g4_100.ipynb`, GPU G4 96GB và `RESUME_RUN_NAME=''`. Cùng 100
câu v2/ba baseline, 6 worker, profile `g4` với KV16/6 GiB và prefill8192/4096.
Notebook tự kiểm tra Blackwell bằng torch BF16, lưu compiled cache, chấm offline
và tạo paired comparison. Chưa chạy inference mới trên G4; profile g4 đã chạy
public1000 trước đây, còn câu trả lời của source mới phải đo qua lượt này.

Dùng `drive_upload_extended_fast_v2_compare_ready/khoa`; mở `colab_extended_fast_100.ipynb` trên A100 và để `RESUME_RUN_NAME=''`. Gói đã chứa submission, snapshot và log của ba baseline. Notebook tự tạo `comparison/m0_comparison.md`; baseline cặp chính là `v10_routes_v2_100_20261106_094203_713773` (PA 0.64). Sau khi kiểm tra 100 câu mới cân nhắc `colab_extended_fast_calib300.ipynb`. Đây là source mới, không resume thư mục run cũ. K=3, 4 worker, mỗi slot tối đa 2 repair; 4B selector chỉ chạy shadow.
