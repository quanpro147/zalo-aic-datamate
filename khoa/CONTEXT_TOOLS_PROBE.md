# Context khóa/grain, công cụ có hợp đồng, probe

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

> **Cập nhật sau P0/P1 (2026-11-03 tối):** contract probe giờ lấy từ `probes.OPS` (schema `anyOf` theo op). Run `h200_p0_p1_20261103`: 71/6/23, PA 0.65; probe 53 completed / 3 unavailable / 44 không dùng, 0 lỗi số cột; 1/103 execution gọi `tools.debt` và fail do kwarg bịa. [Phân tích](analysis/h200_p0_p1_20261103.md). Đoạn dưới mô tả run trước.
>
> **Run H200 trước đó (2026-11-03): 100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

Cập nhật 2026-11-03. Ba hướng đã nối vào inference. Mọi source, test, tài liệu và artifact nằm trong `khoa/`. Không thêm model, fine-tune, luật theo doanh nghiệp/câu hỏi hay đọc đáp án chuẩn trong inference. Không dùng public để bổ sung luật hoặc ví dụ trong đợt này.

## Flow hiện tại

```text
Loader -> profiler/catalog + audited semantic views
  -> đường nhanh hiện có: normalize -> intent/grounding -> metric
     -> nếu trả được trực tiếp: kết thúc, không gọi probe, không đo graph join
     -> nếu fallback hoặc cần đối chiếu bằng code:
        1. Đo và cache evidence khóa/grain/join theo business, bổ sung context
        2. 9B probe không thinking, tối đa 1 request / 3 checks
        3. Kiểm tra request ở local; chạy dispatcher trong sandbox <=5 giây tổng
        4. 9B code có thinking, nhận observations + feedback
        5. Sandbox <=20 giây, cung cấp tools và audit tách khỏi stdout
        6. 4B verify tối đa 1 lần, xem code/execution/tool_audit/probe
        7. Nếu cần: 9B sửa code một lần trong ngân sách code còn lại
  -> validate output, ghi submission và log local
```

Mỗi câu vẫn 300 giây. Probe không trừ lượt code: mặc định vẫn tối đa 2 lượt sinh code và 1 verify. Probe không sinh đáp án ứng viên và không có bỏ phiếu. Thinking của code/verify, token budget cũ và cấu hình GPU giữ nguyên. Lần sửa sau verify vẫn có thể được nhận mà không verify lần hai; rủi ro này có từ flow trước.

## 1. Context có bằng chứng khóa/grain

Source: `datamate/data_context.py`, `datamate/profiler.py`, `datamate/agent.py`.

`key_stats` đo toàn bộ dòng: null, distinct không-null, số dòng trùng khóa và có duy nhất hay không. Bảng rỗng không được coi là chứng minh một khóa. Discovery tự động chỉ xét tối đa 8 cột có tên giống mã/ID/lot/batch mỗi bảng. Nếu không có khóa đơn duy nhất, thử các cặp trong tập này, giữ tối đa 3 khóa ứng viên. Đây là giới hạn discovery, không lấy mẫu dòng để suy ra uniqueness.

`grain_hypothesis` là tập cột định danh duy nhất trong dữ liệu đang có. Nó **không chứng minh** một dòng là đơn hàng, thanh toán hay lần giao. Model phải đối chiếu README/rulebook runtime và schema. Ví dụ `(product_code, lot_code)` duy nhất gợi ý grain sản phẩm–lô; một cột ID duy nhất chưa đủ để gọi mỗi dòng là một đơn.

Join tự động chỉ tìm các cột mã có tên chuẩn hóa giống nhau giữa các bảng; đo tối đa 32 cạnh. Mỗi cạnh có cardinality, số dòng match/unmatched hai phía, null và số dòng inner join dự kiến. Tính bằng tần suất khóa, không materialize tích join. Null bị loại theo cách join SQL; không ép chuỗi `"1"` thành số `1`. Các tên khóa khác nhau và join nhiều cột cần được chỉ rõ qua probe hoặc code.

Evidence được đo một lần khi thực sự đi đường code, cache trong Profiler của business với lock. Context bổ sung tối đa 10.000 ký tự, ưu tiên các cạnh liên quan mentions; ghi rõ số cạnh/chi tiết bị lược. Catalog gốc vẫn giữ mọi tên bảng/cột/type, không loại các bảng thanh toán/hoàn trả chỉ vì không khớp từ khóa. Metadata đầy đủ còn ở `Profiler.structure()`; supplement gửi model là `structure_for(question)`.

## 2. Công cụ tính toán có hợp đồng

Source: `datamate/verified_tools.py`, namespace và audit ở `datamate/sandbox.py`; chữ ký thật đưa vào `datamate/prompts.py`.

| API | Điều kiện và kiểm tra | Kết quả/evidence |
|---|---|---|
| `tools.merge` | Chỉ định hai bộ khóa, cardinality `1:1`/`m:1`/`1:m`; từ chối null/rỗng; mặc định yêu cầu phủ hết khóa trái | Left join, số dòng vào/ra, multiplicity và coverage |
| `tools.debt` | Header duy nhất theo mã đơn; payment duy nhất theo mã thanh toán có thể nhiều cột; ngày và số hợp lệ; policy số dư âm tường minh | Lọc ngày đến hết cutoff, cộng payment theo đơn trước khi map vào header; `_paid_as_of`, `_balance`; tổng tiền và dòng bị loại |
| `tools.lot_balance` | Opening snapshot duy nhất theo grain ít nhất 2 cột; movement ID duy nhất; grain không-null; lượng có dấu cùng đơn vị; mốc snapshot không sau cutoff | Opening + movement trong `(opening_as_of, cutoff]`, outer join ở đúng grain, kiểm đối soát tổng; `_opening`, `_movement`, `_balance` |
| `tools.count_events` | Khóa sự kiện chỉ định rõ, có thể composite; mỗi khóa thuộc một ngày; caller đã lọc trạng thái/đối tượng | Đếm distinct event trong khoảng ngày inclusive, kèm số dòng chi tiết và số sự kiện |

Ba công cụ nghiệp vụ yêu cầu `rule` là trích đoạn nguyên văn ít nhất 12 ký tự từ RULEBOOK hoặc README runtime. Đây là kiểm tra nguồn chính sách, **không tự chứng minh trích đoạn có nghĩa đúng**. Không suy diễn opening debt/stock từ dữ liệu thiếu. Lot có grain mới không nằm trong opening mặc định bị từ chối; chỉ nhận `missing_opening='zero'` khi caller có căn cứ runtime cho số mở đầu bằng 0.

Các công cụ không tự đoán cột, trạng thái cần loại, kênh, đơn vị hoặc mức độ đầy đủ của dữ liệu. 9B phải bind/lọc đúng và 4B phải kiểm tra các bước này. Công nợ không tự áp mặc định COD/hủy vào mọi ngành; dùng runtime rulebook. Phép tính dùng số thực hữu hạn, phần làm tròn đáp án vẫn theo helper/rulebook.

Mỗi execution có `tool_audit` riêng, giữ 30 mục cuối và đếm `tool_audit_omitted`. Audit không mất khi stdout quá dài. Thiếu cột, sai kiểu, vi phạm grain/cardinality hoặc điều kiện công cụ đều thành `ToolContractError` và audit failed. Sandbox không nhận đáp án của execution có audit failed, kể cả code đã `except` lỗi; lỗi/audit được trả làm feedback cho lượt sửa.

Code pandas/SQL và helper cũ vẫn dùng được. Execution không gọi tools có audit rỗng và **không có nghĩa đã qua kiểm tra công cụ**. Đạt hợp đồng chỉ chứng minh những bất biến đã kiểm, không bảo đảm toàn bộ đáp án đúng về ngữ nghĩa.

## 3. Probe có giới hạn

Source: `datamate/probes.py`, `contracts.py`, `llm.py`, `agent.py`.

9B dùng stage `probe`, **không thinking**, tối đa **512 output token**, strict JSON schema. Tối đa một lượt plan với 3 checks; `checks: []` để bỏ qua khi evidence đủ. Khi không có bảng, bỏ qua cả request. Chỉ đi probe khi thật sự vào `_code_path`, bao gồm lúc đối chiếu một metric đáng ngờ.

| Phép kiểm tra | Evidence |
|---|---|
| `describe` | Số dòng, dtype, null, distinct cho tối đa 3 cột |
| `key` | Khóa đơn/composite có trùng/null không, trên toàn bộ dòng |
| `join` | Hai bảng/khóa tường minh, cardinality và coverage, không tạo bảng join lớn |
| `date_bounds` | Min/max, số ngày parse được/không được; không suy ra completeness từ range |
| `find_values` | Tìm literal substring, số dòng match, tối đa 5 giá trị × 128 ký tự; không regex |

Mỗi check bắt buộc đủ các trường `op, table, columns, right_table, right_columns, value, limit`. Các trường không dùng phải null/[] theo contract. Validator chặn tên bảng/cột không tồn tại, thuộc tính lạ, số checks/columns/limit vượt ngưỡng và mọi op ngoài danh sách. Không nhận Python, SQL, filesystem, network hay đường dẫn file.

Agent dựng lệnh dispatcher ở local sau validation, dùng chính cơ chế killable process của sandbox. **5 giây là tổng xử lý local của cả plan**, không phải deadline riêng cho mỗi check; thời gian request model vẫn nằm trong ngân sách câu 300 giây. Output report tối đa 6.000 ký tự; nếu phải bỏ observation thì báo số bị lược, không cắt JSON giữa chừng.

Plan JSON sai/bị cắt, tên cột sai hoặc probe timeout: log `unavailable`, chuyển sang code cùng evidence về lỗi; không sửa plan hay gọi model probe lần hai. Server model chết vẫn là infrastructure error và runner dừng batch như trước. Observations được đưa vào cả lần code đầu, lần sửa và verify, không đưa đáp án metric vào để model bắt chước.

## Kiểm chứng đã thực hiện

- Toàn bộ **146/146 unittest đạt**, thời gian unittest **20,570 giây**; 29 test mới trong `tests/test_context_tools_probe.py`. Log UTF-8: `validation/context_tools_probe_tests.log`.
- Test tổng hợp phủ: composite key, null/duplicate, join many:many, coverage, đổi tên cột/đảo dòng, payments đến cuối ngày, credit balance, thiếu ngày/amount, snapshot/lô mới/duplicate movement, distinct event, op/tên/limit probe sai, timeout/failover, budget code/review và deadline câu.
- Có test Agent chạy probe → code gọi `tools.debt` → audit → verify bằng **tiến trình CPU thật** trên fixture giả. Kiểm tra audit sống qua stdout dài và failure bị code bắt vẫn chặn đáp án.
- CLI **100 câu hoàn toàn tự tạo**, 10 schema/tên bảng thay đổi: **100 submission rows / 100 logs / 0 lỗi / 100 probe-stage events / 100 context có structural evidence**, wall **20,781 giây**. Backend mock trả checks rỗng và cố ý abstain; không phải phép đo chất lượng model. Artifact: `results/context_tools_probe_synthetic100/`; receipt: `validation/context_tools_probe_mock100.json`; script tái tạo: `validation/context_tools_probe_smoke.py` (cần thư mục kết quả mới).
- Hash 6 file GPU/launcher/notebook/remote giữ nguyên so trước đợt sửa. Receipt: `validation/context_tools_probe_acceptance.json`, snapshot `context_tools_probe_gpu_before.json`.

## Kiểm chứng model thật và việc còn thiếu

Đã chạy `h200_context_tools_probe100_20261103`: **69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây, peak 29.185546875/17.255859375 GiB. Probe 50 calls: 34 completed, 16 unavailable do schema cho nhiều cột nhưng validator chỉ nhận một cột ở date_bounds/find_values. Không probe nào yêu cầu key/join. **0/92 execution gọi checked tools**; thư viện có nhưng model chưa sử dụng, chưa thể kết luận hiệu quả thực tế của tools.

Sáu câu lỗi runner bị NoneType.get, đã tính trong abstain. Có mock tái hiện đường final=None; exception gốc của sáu câu thật chưa giữ được, init CPU không tái hiện. Không coi CPU/mock là chất lượng model, không quy mức tăng PA cho một thành phần, không gọi tập 100 đã xem là holdout.

Bước tiếp: **P0 runner → P1 probe contract → P2 tool binding/dispatch → P3 debt/lot → P4 evaluation** trong [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md). Các bước này chưa triển khai. Đọc [báo cáo run](analysis/h200_context_tools_probe100_20261103.md) và [HANDOFF.md](HANDOFF.md) trước khi sửa. Giữ cấu hình GPU, số lần code/review và điều kiện bảo mật đã chốt.
