# Registry gọn và binding công nợ — đã đo H200, chưa dispatch được debt

Ngày 2026-11-03. Phạm vi được người dùng chốt sau khi review kế hoạch Claude: registry gọn cho 4 tools, dispatch công nợ trước, dữ liệu giả và bộ đo verifier offline. Không triển khai binding tồn kho/giao hàng, V1/V2, fine-tune hoặc thêm model. Đã đo H200 **77/7/16, PA 0.70**, nhưng **0/6 bind debt dispatched**, cả 6 câu công nợ abstain; mốc trước là 71/6/23, PA0.65. Không quy mức tăng PA cho binding.

## Source đã làm

| File | Vai trò |
|---|---|
| `datamate/tool_specs.py` | Khai báo 4 tools, kiểu tham số, signature, policy, rule quote, ví dụ synthetic, JSON binding fields, binder gom lỗi |
| `datamate/verified_tools.py` | Kiểm AST và wrapper runtime cùng dùng registry; giữ thuật toán arithmetic của tools; audit failed có tên tool |
| `datamate/debt_binding.py` | Eligibility cấu trúc, JSON schema debt-only, validator, whitelist filters/reductions và dispatcher |
| `datamate/agent.py` | `bind` thay lần code đầu ở câu debt đủ ứng viên; code fallback còn một lượt; verify policy giữ nguyên |
| `datamate/sandbox.py` | Cung cấp dispatcher local trong fresh process, qua pipeline output/audit sẵn có |
| `contracts.py`, `llm.py`, `prompts.py` | Strict bind schema, nhiệm vụ riêng, cùng thinking/output allowance của code, prompt signatures từ registry |
| `validation/synthetic_shops.py` | Fixture hoàn toàn tự tạo, oracle Decimal độc lập, xuất mock split |
| `tools/build_verifier_set.py`, `tools/score_verifier.py` | Dựng và chấm tập candidate cố định offline, không gọi model |
| `tools/analyze_probe_run.py` | Thêm số binding status/outcomes và executions theo bind/code |

## Registry

`TOOL_SPECS` là nguồn signature/type/policy/example. Runtime binder chuẩn hóa Frame, Column, Columns, Date, Policy, bool, RuleQuote; báo cùng lúc lỗi tham số lạ/thiếu/trùng/sai kiểu hoặc cột không có. Columns khai báo frame tham chiếu (grain lot phải có ở cả opening và movements). AST chỉ kiểm phần biết được từ literal; biểu thức động và `*args/**kwargs` được trì hoãn đến runtime, không tự thực thi để đoán.

Runtime vẫn kiểm uniqueness/null, cardinality, số/ngày hợp lệ và đối soát. Rule quote chỉ bỏ ngoặc bọc và chuẩn hóa khoảng trắng; cần >=12 ký tự khớp runtime README/RULEBOOK. Điều này xác nhận nguồn, **không chứng minh ngữ nghĩa policy**. Prompt có ví dụ tự tạo từ registry, không thêm ví dụ/alias từ câu sai/public.

## Flow công nợ

```text
Fast path hiện có (không thay policy)
 -> khi vào code: probe hiện có
 -> câu debt + có header key duy nhất / journal có ngày,số,khóa nối đo được?
      không: code path cũ
      có: bind JSON (attempt 1, thay code request 1)
          -> validate runtime table/column/policy/quotes/filters/reduce
          -> dispatcher local <=20 giây: filter -> tools.debt -> reduce -> answer
          -> một verify hiện có
          -> nếu cần: code attempt 2, không có attempt 3
```

Eligibility chỉ là lời mời model đề xuất mapping, không tự chứng minh header là hóa đơn hoặc journal đầy đủ. Dò cột cấu trúc có giới hạn (12 cột/table; composite đôi trong 8 cột khi không có single key); hỗ trợ tên khóa khác nhau/không nằm trong từ điển; kết quả được cache trong Agent theo business. Không có ứng viên hoặc model không chứng minh được ngữ nghĩa thì fallback/decline.

Stage `bind` dùng cùng budget code: base output 3072 + thinking cap 4096, cùng sampling đã chốt. Mặc định tổng **bind+code <=2**, verify <=1, 300 giây/câu. Probe vẫn 1 request/3 checks/512 output token/5 giây tổng local. GPU, KV, workers và context không đổi.

Plan yêu cầu:

- `inputs`: headers/payments là hai bảng thật khác nhau; `params` đúng registry debt signature, cutoff không sau as_of.
- `evidence`: quotes runtime cho header_grain, invoice_total, payment_grain, coverage và policies. Thiếu/bịa quote bị bác; model/verifier vẫn cần hiểu ý nghĩa đúng.
- `filters`: tối đa 8 phép whitelist eq/ne/in/not_in/gt/ge/lt/le/date_between; chỉ rõ input, cột, values và quote từ câu hỏi/rulebook/readme. Không nhận Python/SQL.
- `reduce`: sum số dư hóa đơn; count_positive đếm **hóa đơn** còn dư dương, không đếm khách; group_sum theo identity column và label duy nhất. Scalar trả number, group trả table. positive_only là tham số tường minh. Top-k/comparison/opening-debt hay nghiệp vụ chưa hỗ trợ phải decline, không tự đổi yêu cầu.
- Model có thể trả `tool=none`, inputs/params/evidence/reduce=null, filters=[] và lý do; vẫn đã dùng attempt 1 nên còn một lần code.

**Filter không bắt buộc phải có dòng match.** Ví dụ khách hợp lệ không còn đơn phù hợp có thể cho kết quả 0. Bound ngày không cần xuất hiện nguyên giá trị trong dữ liệu; date_between tính hết ngày. Unknown cột/nguồn luật vẫn bị bác, không tự bỏ filter.

Không có nhánh `BOUND` nằm sẵn trong lượt hai: mỗi sandbox là fresh process. Bản này chỉ dispatch khi có reduction được hỗ trợ; trường hợp khác decline rồi chuyển code. Vì vậy không phụ thuộc DataFrame còn sót giữa attempts và không serialize nguyên bảng về prompt.

## Audit, lỗi và verify

`log.bind.status`: not_eligible, declined, invalid, tool_failed hoặc dispatched. Mỗi execute ghi generation_stage bind/code. Audit debt có binding/evidence, số dòng trước/sau filter, grain, cutoff và totals; reduction có audit riêng.

Binding JSON/contract sai → feedback đủ lỗi, còn một lần code. Nếu đã dispatch mà tool/dispatcher thất bại thì code sửa phải thực sự gọi debt tool có audit passed; không trả đáp án tính lại bằng raw arithmetic để lách failure. Không âm thầm bỏ tham số hay điều kiện.

**Policy verifier giữ nguyên:** answer đầu được verify một lần; fix có thể sửa và bản sửa được nhận không verify lại theo policy hiện hành. Bản sửa vẫn phải qua sandbox/static/runtime contracts. Không thêm verify, không đổi confidence threshold hay chuyển fix thành abstain vô điều kiện. System API được sinh từ registry nên phần hướng dẫn namespace có thay đổi; chưa đo ảnh hưởng lên model.

## Kiểm chứng CPU và mock

Toàn suite **177/177**, **33.257 giây**, gồm **20 test mới** tại `tests/test_debt_binding.py`. Log: `validation/debt_binding_tests.log`.

Test gồm: signature/type matrix, thêm fake tool qua spec+method mà không sửa các chỗ khác, schema bind hợp lệ, normalize literal/dynamic AST, thu đủ lỗi, 20 biến thể schema/row/column tự tạo, scalar/group ledger, filter rỗng, bound ngày không có dòng, quote/cột/policy/op sai, payment duplicate, ambiguous customer labels, deadline/truncation, fallback đúng 2 attempts, failed audit không bị lách, và Agent → sandbox CPU thật → debt → verify.

Oracle dùng Decimal và vòng lặp độc lập với tools/dispatcher/pandas aggregation. Các fixture kiểm hai chính sách credit và cutoff cuối ngày; chúng vẫn cùng họ cấu trúc ledger, **không phải bằng chứng tổng quát hóa sang mọi ngành**.

Kiểm AST trên **195** executions của hai run cũ: **1** bị bắt, **0 false positive mới**. Receipt: `validation/debt_binding_static_replay.json`. Không dùng gold trong phép kiểm AST.

Mock CLI100 dùng dữ liệu hoàn toàn tự tạo tại `results/debt_binding_synthetic100/input/`. Lượt final **100 rows/logs, 0 lỗi, 100 bind calls, 24.015 giây**, tối đa 2 generation + 1 verify, source hash không đổi; receipt `validation/debt_binding_mock100_final.json`; mock chủ động decline binding và abstain, không phải phép đo tool accuracy. Dispatch thực được kiểm riêng bằng scripted LLM và fresh CPU subprocess. Xem receipt cho thời gian/số rows/logs cuối cùng.

## Bộ đo verifier offline

Đã dựng `results/verifier_fixed_candidates_20261103/candidates.jsonl`: **82 candidate, 54 câu riêng, 24 doanh nghiệp** từ hai run đã có. Nhãn lấy từ candidate execution đối chiếu gold offline, không lấy final answer có thể đã bị fast override. Request model tách riêng qua `evaluation_request()`; nhãn, gold, verdict cũ và kết quả repair không được đưa vào request.

Request được dựng từ context/payload gốc và system prompt hiện tại, có snapshot text trong dataset; **không khẳng định là HTTP request lịch sử giống từng byte**. Đây là dữ liệu đã xem, có tương quan theo câu/doanh nghiệp, không phải holdout.

Baseline offline khớp phân tích cũ: ok **29 đúng/4 sai**, fix **21 đúng/27 sai**, unreviewed **1 sai**. Điểm trên 82 candidate: accept_original **18**, historical_pipeline **19**, ok_only **25**. Đây là mô phỏng, không phải PA mới và không đổi policy đang chạy.

Khi chấm verdict mới, scorer kiểm format/finish_reason; không dùng bản sửa lịch sử để đo chính sách sửa dưới feedback mới vì counterfactual đó chưa được sinh. Chưa gọi/replay 4B trên GPU, chưa thử prompt checklist/V1 hay policy V2/fine-tune.

Lệnh offline (dùng tên out mới):

```powershell
python khoa/tools/build_verifier_set.py --run khoa/results/h200_context_tools_probe100_20261103 --run khoa/results/h200_p0_p1_20261103 --answers khoa/samples100/answers.jsonl --rulebook khoa/samples100/rulebook.md --out khoa/results/NEW_SET/candidates.jsonl
python khoa/tools/score_verifier.py --dataset khoa/results/NEW_SET/candidates.jsonl --out khoa/results/NEW_SET/baseline_score.json
python khoa/tools/score_verifier.py --dataset khoa/results/NEW_SET/candidates.jsonl --predictions khoa/results/NEW_SET/new_verdicts.jsonl --out khoa/results/NEW_SET/new_score.json
```

Prediction file dùng candidate id của dataset, verdict/ issues/confidence theo contract hiện tại, optional finish_reason. Chỉ công cụ `tools/` đọc gold để gắn nhãn offline; inference không import các công cụ này.

## Bước tiếp và giới hạn

Đã chạy H200 `h200_debt_binding100_20261103`, **77/7/16, PA0.70**, inference800.469 giây; peak29.142578125/17.328125 GiB. Warmup mới có bind và 178 CPU tests đạt; service thực nhận schema. **3 bind declined, 3 invalid, 0 dispatched**. Hai invalid bịa/paraphrase quote/cột; một bị cắt; decline có cả phần ngoài năng lực API (thu nợ theo kỳ/lookup tên) và hiểu sai rằng không có structured filters. Thiết kế thư viện đúng trên fixture nhưng model binding thật chưa thành công. Chi tiết [analysis](analysis/h200_debt_binding100_20261103.md). Không sửa source theo các câu sai trong run này.

Giữ cùng 100 câu làm regression, source/output folder mới, không gọi đó là holdout. Đo eligibility/decline/invalid/dispatched/tool_failed, audit passed/failed, debt outcomes, 2-attempt/1-review budgets, latency và cleanup. Không sửa public hay logic theo ID. Tồn kho/giao hàng binding, verifier V1/V2, thu thêm train candidates và fine-tune đều ngoài đợt đã chốt.
