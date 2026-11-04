# Pipeline hiện tại và phần dự kiến sửa

> **Source sau NEXT_FIXES 2026-11-04:** trước sandbox, code được parse/static-check imports, undefined globals, top-level return, answer signature và checked-tool calls. Sandbox hỗ trợ import helpers/tables/tools cùng table globals. Code response chỉ chạy fenced block cuối hoặc suffix parseable; prose/malformed được đưa sang repair. Debt bind dùng R###/M###/Q### thay quote. Verifier policy, 2 code attempts/1 verify và GPU profile không đổi. CPU/replay: 197 tests đạt, 0 residual runtime import/name trên 14 lỗi cũ, 0 static block trên execution cũ từng có answer. [Chi tiết](analysis/next_fixes_cpu_20261104.md).

> **Đo mới nhất 2026-11-04:** dedicated verifier context + CPU evidence đã chạy H200 full100: **75/3/22, PA0.72**, 0 lỗi. Tuy final wrong giảm, 4B false-fix tăng lên **69.231%** và `ok` precision còn **80%**; chưa được coi là verifier đã tốt hơn. Prompt verify median **8173.5 token**. [Báo cáo](analysis/h200_verifier_context100_20261104.md).

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Cập nhật source sau registry/debt binding; CPU đã kiểm, GPU gần nhất vẫn là source trước sửa tại `h200_p0_p1_20261103`. Run thật **71 đúng / 6 sai / 23 abstain, PA 0.65**; trong [kế hoạch](IMPROVEMENT_PLAN.md) P0/P1 đã xong, P2–P4 còn lại. [STATUS.md](STATUS.md) là nơi đối chiếu số đo. Bản flow lịch sử ở [history](history/20261103_before_claude/AGENT_FLOW.md).

## 1. Chuẩn bị local

`run.py` đọc questions/rulebook/calendar, nhóm câu theo business để dùng lại bảng; 6 worker xử lý các business, câu trong một business tuần tự. ID phục vụ điều phối/log/resume, không chọn logic đáp án.

`load_business` đọc CSV/Excel/SQLite và cleaning/cache → `build_views` dựng semantic views/role audit → `Profiler.cached` lập catalog/schema/value index → `Sandbox` nạp bảng → `Agent` nhận rulebook/calendar và views. Catalog dùng mẫu để mô tả, execution luôn dùng full tables.

Semantic views gồm orders, lines, products, customers, payments, returns và tên/mã nhân viên khi suy ra được. Audit về key, join coverage, parse ngày/status và totals; vai trò không đạt thì metric phụ thuộc không chạy. Role mapping/name match chưa tự chứng minh mọi ngữ nghĩa ngành đều đúng.

Không đọc answers.jsonl trong inference. Gold được evaluate offline sau khi runner kết thúc.

## 2. Luồng mỗi câu hiện có

```text
classify + time hints + catalog/context + semantic summary
  |
  +-- Không đủ audited views / ngoài metric được hỗ trợ ------------------+
  |                                                                      |
  +-- FAST: normalize -> rules intent + 9B intent -> grounding              |
       |                                                                  |
       +-- hai intent tương đương -> chọn                                 |
       +-- lệch/thiếu một bên -> 4B intent_verify rules/llm/none             |
       +-- none hoặc metric NotApplicable/lỗi ----------------------------+
       |                                                                  |
       +-- metric có answer                                                |
            +-- thường, không nghi ngờ -> trả fast                          |
            +-- hard hoặc 0/rỗng/không hữu hạn -> CODE để đối chiếu --------+|
                                                                          ||
                CODE <----------------------------------------------------++
                  structural key/grain/join context
                  -> một lượt 9B probe -> validate -> dispatcher local
                  -> 9B code -> sandbox + tool_audit
                  -> nếu có answer: tối đa một lượt 4B verify
                  -> nếu cần, sửa trong số lượt code còn lại
                  -> chọn kết quả / abstain
```

### Fast path

Chỉ vào khi có views sales đủ audit, metric family và category phù hợp. 9B `normalize` viết lại ngôn ngữ, giữ số/tên/mã; bản lỗi, rỗng, bị cắt hay mất số bị bỏ. Parser luật đọc câu gốc, chỉ thử câu rewrite nếu câu gốc không ra; 9B intent vẫn đọc câu gốc độc lập.

Intent có metric, period/compare_to, filters, operation/rank/unit/output... Grounding dùng entities/runtime views để quy tên/mã duy nhất, canonical shift và calendar; unknown/ambiguous bị loại. Hai intent bằng nhau thì chọn; nếu lệch thì 4B chọn rules/llm/none. Không cho 9B intent biết đáp án hay intent của parser luật.

`metrics.run` tính bằng hàm tất định; rule runtime khác bản được hỗ trợ, thiếu vai trò hoặc điều kiện chưa hiện thực thì NotApplicable, chuyển code. Không tự bỏ filter để trả zero.

Fast answer bình thường trả trực tiếp, **không probe/đo graph join**. Với câu hard hoặc kết quả nghi ngờ (numeric 0, list/table rỗng, không hữu hạn; share ngoài miền), code đối chiếu độc lập:

- Cùng output → nhận fast.
- Code abstain/lỗi → giữ fast không đáng ngờ; số 0/rỗng chưa xác nhận thì abstain.
- Mâu thuẫn → chỉ giữ fast không đáng ngờ nếu hai grounded intent đồng ý; trường hợp khác abstain. Không dùng selector vote để bỏ metric.

### Structural context

Khi thực sự vào code/probe/verify, Profiler đo/cache full-row uniqueness/null/duplicate của tối đa 8 cột mã/table; thử composite đôi khi không có khóa đơn. Đo tối đa 32 join candidates có tên khóa chuẩn hóa giống nhau, cardinality và coverage theo full rows, không materialize join nhiều-nhiều.

Supplement tối đa 10.000 ký tự, ưu tiên cạnh theo mentions, ghi số chi tiết bị lược; catalog gốc vẫn có mọi tên bảng/cột/type. Khóa duy nhất là bằng chứng cấu trúc, grain nghiệp vụ vẫn là giả thuyết cần README/rulebook. Join khóa đổi tên/composite có thể được probe/code chỉ rõ.

### Probe hiện tại

9B `probe`: một request, không thinking, tối đa 512 output token; plan <=3 checks thuộc describe/key/join/date_bounds/find_values. Không có bảng thì bỏ cả request; model có thể trả checks rỗng. Validator kiểm fields/op/limit/tên cột/bảng trước khi Agent dựng dispatcher code local; không nhận Python/SQL do model gửi.

Cả plan chạy trong killable sandbox tối đa 5 giây local, báo cáo <=6000 ký tự và ghi phần lược. Observations được đưa vào code đầu, repair và verify; không đưa fast numeric answer vào để code bắt chước. Probe lỗi/bị cắt/timeout → unavailable, không gọi lại probe và không trừ code attempt. Model service chết vẫn là infrastructure error.

**P1 đã sửa:** `probes.OPS` định nghĩa số cột/phía phải/value theo từng op; wire schema (`anyOf` theo op, join tách theo 1/2/3 khóa), validator và câu chữ prompt đều sinh từ bảng này. date_bounds/find_values nhiều cột bị chặn ngay ở grammar. Trùng cột và tên bảng/cột thật vẫn do validator local kiểm. Run `h200_p0_p1_20261103`: 53 completed / 3 unavailable (2 tên sai, 1 bị cắt) / 44 không dùng, 0 lỗi số cột.

### Code và verify

Mặc định tối đa **2 lượt code + 1 verify trong 300 giây/câu**, không có independent candidate/voting hay plan/plan_verify. Runtime error cũng tiêu code attempt.

1. 9B code có thinking, base output 3072 + reasoning cap 4096 = tổng 7168 token. Code dùng tables/pd/np/sql, Periods/helpers và namespace tools; không dựng dữ liệu thật từ sample.
2. Sandbox chạy <=20 giây: Linux worker giữ bảng và fork fresh child mỗi attempt; Windows spawn mỗi attempt, state mutation không lây qua câu/lượt.
3. Không có answer hoặc execution error → sửa nếu còn lượt code.
4. Answer đầu tiên → 4B verify đúng một lời gọi, thinking cap 2048 + base output 384 = tổng 2432. System riêng chỉ audit; packet có toàn code đánh số dòng, rules/runtime context, independent CPU facts đo trước mutation, helper trace, execution/audit/probe. ok và confidence >0.5 thì nhận; confidence không phải xác suất đúng. Run mới có 40 review, false-fix 69.231%; evidence không tự bảo đảm verdict đúng.
5. fix → sửa code nếu còn lượt; lần sửa có answer sau verify được nhận **không verify lại**. Nếu lần một runtime error, lần hai mới có answer thì vẫn cần verify; bị fix/hỏng lúc hết lượt thì abstain. Review hỏng/bị cắt không được salvage thành ok.

Repaired chưa verify lại là rủi ro hiện hành, không tự thay policy hoặc thêm vòng review trong P0/P1.

### Checked tools: library đã có, dispatch còn thiếu

Sandbox cung cấp instance `tools.merge`, `tools.debt`, `tools.lot_balance`, `tools.count_events`. Chúng kiểm keys/cardinality/dates/numeric/reconciliation theo input/policy caller bind; nghiệp vụ cần quote runtime rule/readme. Quote tồn tại không chứng minh đã chọn đúng chính sách, filter hoặc đơn vị.

Tool errors có audit failed kể cả thiếu cột/kiểu và bị code bắt; execution có failed audit không được trả answer. Audit tách stdout, giữ 30 mục cuối và số bị lược. Raw pandas/SQL/helper cũ vẫn dùng được; **audit rỗng = chưa kiểm bằng tools**.

**Kiểm lời gọi trước khi chạy (mới, chưa chạy GPU):** `_code_path` gọi `static_tool_errors(code)`. Lời gọi `tools.*` sai chữ ký thì không vào sandbox; execution nhận lỗi liệt kê mọi tham số bịa/thiếu/policy sai kèm chữ ký đúng, và lượt sửa (vẫn tính vào 2 lượt code) dùng phản hồi đó. Khi chạy, tool nhận khóa là chuỗi hoặc list, `rule` bỏ ngoặc bọc ngoài.

Run PA 0.60 có **0/92 execution gọi tools**; run P0/P1 có 1/103 (sai chữ ký), dù system prompt đưa signatures. **Đã có debt-only binding/dispatch**: structural eligibility cache theo business → `bind` JSON thay attempt code đầu → local validate quotes/columns/policy/filters/reduce → sandbox dispatch debt và audit → verify hiện có. Bind invalid/decline hoặc tool_failed chỉ còn một lượt code; sau tool_failed, repair cần passed debt audit. Chưa bind tồn kho/giao hàng. Không có BOUND qua fresh process; chỉ hỗ trợ reduction sum/count_positive-invoices/group_sum, ngoài miền thì decline. Chi tiết API tại [CONTEXT_TOOLS_PROBE.md](CONTEXT_TOOLS_PROBE.md).

## 3. Writer, exception và lỗi chưa sửa

Runner validate prediction, writer chính ghi row/log local, flush/fsync, hỗ trợ resume; infrastructure error ghi run_failure và dừng batch thay vì tạo cả tập abstain.

**P0 đã sửa:** kết quả fast `None` (“không chọn”) không còn được gán vào prediction. Mọi exception thường trong `solve` thành abstain kèm `error`, `error_phase` (context/fast/code), `error_stage` (stage gọi cuối) và traceback; prediction sai định dạng thành abstain kèm `invalid_prediction`. `business_job` tách lỗi khởi tạo (`error_stage=business_init`, ghi cho từng câu của business đó) với lỗi từng câu (chỉ câu đó abstain, câu sau vẫn chạy). Model service chết dùng sentinel `STOP` riêng, runner vẫn dừng batch và ghi run_failure.

Run `h200_p0_p1_20261103` có 0 câu lỗi. Trigger gốc của 6 lỗi ở run PA 0.60 không tái xuất nên vẫn chưa xác nhận; đường cascade đã bị chặn bằng test (`tests/test_runner_isolation.py`).

## 4. Truyền thông tin và tài nguyên

LocalLLM gửi system/user qua HTTP Chat Completions. H200 local ports 18000/18001 qua SSH đến coder/verifier 8000/8001; prompt được alias tên nhạy cảm tại local trước khi gửi và restore output ở local. Không upload source/dataset/report, remote tắt request logging; kết quả/reasoning/debug ở local. Đã được người dùng cho phép real prompt xử lý trong RAM/GPU theo điều kiện này.

Hai checkpoint BF16 cố định. H200 KV 11/8 GiB, Colab/máy chấm 6/1.5 GiB; mỗi model <30 GiB, 6 workers/inflight/sequences, context32768/prefill2048. Không thay GPU/budgets trong P0–P3. `all` warmup/run/evaluate/export rồi trap stop/clean; `run` riêng không có trap tự quản lý.

## 5. Phần đã làm và phần còn lại sau P0–P3

- P0: Agent luôn trả prediction hợp lệ; lỗi từng câu giữ traceback/stage gốc, không bỏ các câu sau; init/service failures được phân loại riêng.
- P1: cùng contract op cho schema/prompt/validator; ngăn multi-column date_bounds/find_values không hợp lệ ngay từ output contract.
- P2: mapping/binding runtime đủ bằng chứng → whitelisted dispatch tools có audit; chưa chắc thì fallback/NotApplicable. Không thêm planner/reviewer call ngoài budget.
- P3: củng cố ledger và lot invariants bằng synthetic/schema perturbation, không luật theo doanh nghiệp/ID hoặc few-shot từ câu sai.
- P4: CPU/mock đạt trước, rồi một run100 regression output mới, đo thật số tool dispatch/probe errors/PA/latency/VRAM và cleanup. Chưa có số nghiệm thu nào cho flow đích này.

## Stage bind mới (CPU/mock đạt, chưa đo model)

Ở câu debt có ứng viên cấu trúc đo được, `bind` thay request code thứ nhất, cùng 3072 output + 4096 reasoning cap; không thêm request. Plans cần nguồn runtime cho grain/total/journal/coverage/policy và reference cho filters. Local validate không coi một quote có thật là chứng minh ngữ nghĩa; 4B vẫn kiểm như trước. Bind từ chối/invalid → code còn một lượt, không attempt 3. Candidate bound → policy verify/fix/repaired hiện hành giữ nguyên.

Frames không truyền qua attempts. Scalar/group reduction được dispatcher thực hiện ngay; unsupported reduction decline, không có nhánh BOUND tồn tại ngầm. Date bounds không cần xuất hiện trong cột, filter empty hợp lệ; code không được bỏ filter. Audit giữ table/column bindings, nguồn evidence, số dòng trước/sau filter và totals. Chi tiết [DEBT_BINDING.md](DEBT_BINDING.md).

## Kết quả thực nghiệm của flow bind hiện tại

Run mới PA0.70 đã qua warmup bind schema, 178 CPU tests và 100 câu thật, nhưng 6 debt bind đều declined/invalid, không dispatch. Do đó flow bind mô tả trên là implementation đã nối và thử, **không phải đường đã được model dùng thành công trên benchmark**. 44 fast đúng; fast+code9 đúng/1abstain; code24 đúng/7sai/15abstain. Policy verifier không đổi. Xem analysis/h200_debt_binding100_20261103.md trước khi chọn sửa tiếp.
