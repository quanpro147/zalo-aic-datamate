# Kế hoạch: tools tổng quát (T) → P2 binding/dispatch (B) → 4B verifier chính xác hơn (V)

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Viết 2026-11-03 cho Codex. Đọc trước: [HANDOFF.md](HANDOFF.md), [STATUS.md](STATUS.md), [AGENT_FLOW.md](AGENT_FLOW.md), [analysis/h200_p0_p1_20261103.md](analysis/h200_p0_p1_20261103.md), [analysis/verifier_4b_20261103.md](analysis/verifier_4b_20261103.md). Kế hoạch này thay mục P2 của [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md); P3 (công nợ/tồn kho) làm sau khi B đạt.

**Scope người dùng chốt mới hơn:** T thu gọn cho 4 tools + B chỉ công nợ + fixtures + V0 bộ đo offline. Các mục B tồn kho/giao hàng và V1/V2/V3 dưới đây là kế hoạch mở rộng, chưa được triển khai trong đợt này. Registry/debt CPU đã đạt; xem DEBT_BINDING.md. Không có BOUND ngầm giữa sandbox; filter giá trị không match có thể hợp lệ; checklist 7 mục phải cân nhắc budget output 384; chọn policy không dựa trên 82 mẫu như dữ liệu độc lập (chỉ 54 câu).

Lịch cũ ghi hạn Docker **16/11**. Thứ tự kế hoạch cũ: **T → B → V1 → V2**, với V0 làm song song. Mỗi bước phải đạt CPU/mock trước khi qua bước sau. Chỉ chạy GPU ở các mốc ghi rõ.

## Mốc hiện tại

- Run `results/h200_p0_p1_20261103/`: **71/6/23, PA 0.65**, 0 lỗi runner. 1/103 execution gọi tools, thất bại vì sai chữ ký.
- Sau run đó Claude đã thêm, **chưa chạy GPU**:
  - `static_tool_errors()`: kiểm AST mọi lời gọi `tools.*` trước khi chạy;
  - `call_problems()` dùng chung cho kiểm tĩnh và lúc chạy;
  - `_cols()` cho khóa dạng chuỗi hoặc list; `_rule()` bỏ ngoặc bọc ngoài;
  - một ví dụ gọi `tools.debt` trong prompt.
  157/157 CPU tests đạt. Kiểm trên 195 code thật: bắt đúng 1 lời gọi sai, 0 báo nhầm.
- Verifier: `ok` đúng 29/33; `fix` đúng 27/48. Bản sửa sau `fix` được nhận không verify lại: ra 16 sai / 1 đúng trên 27 câu gốc sai, và làm mất 12 trên 21 câu gốc đúng. Mô phỏng: chính sách hiện tại 19 điểm, bỏ verifier 18, `fix → abstain` 25 (trên 82 câu, chênh lệch cùng cỡ phương sai giữa hai run).
- **Không có holdout theo doanh nghiệp:** 30/30 doanh nghiệp train đều có trong samples100. Tính tổng quát phải đo bằng doanh nghiệp tổng hợp (mục D).

## Ràng buộc giữ nguyên

- Chỉ sửa trong `khoa/`. Không đọc gold trong inference. Không có logic theo business_id/question_id/tên shop. Không thêm luật, alias hay few-shot lấy từ public hoặc từ câu sai của bộ 100. Ví dụ trong prompt phải là dữ liệu tự tạo.
- Hai checkpoint cố định (Qwen3.5-9B + 4B, tổng 14.31B tham số). Không đổi KV/GPU. Mỗi câu tối đa **2 lượt code + 1 verify**, 300 giây. Probe giữ như hiện tại. Không thêm model call, voting hay candidate độc lập ngoài những gì kế hoạch này nêu rõ.
- Một thay đổi chỉ được coi là cải thiện khi có số đo; số trên bộ 100 đã xem không đủ để chứng minh tổng quát.
- H200: chỉ dùng `h200.sh all` (có trap stop/clean), output vào thư mục mới, không ghi đè run cũ. Không đưa dữ liệu/source/report lên remote.
- Không commit/push nếu người dùng chưa yêu cầu.

---

## T — Tools tổng quát bằng một registry khai báo

**Vấn đề:** các sửa hiện tại (khóa chuỗi/list, bỏ ngoặc ở rule, gợi ý filter) nằm rải trong từng method. Mỗi tool mới hoặc mỗi kiểu lỗi mới lại phải vá riêng.

**Thiết kế:** giống `probes.OPS`, tạo **một nguồn khai báo duy nhất** cho mọi tool, từ đó sinh ra mọi thứ khác.

1. Tạo `datamate/tool_specs.py` với `TOOL_SPECS: dict[name -> ToolSpec]`. Mỗi tham số khai báo một **kiểu ngữ nghĩa**, không khai báo theo tên cụ thể:

   | Kiểu | Chuẩn hóa (một chỗ duy nhất) | Kiểm tra |
   |---|---|---|
   | `Frame` | không | là DataFrame |
   | `Column(of=frame_param)` | chuỗi hoặc list 1 phần tử → tên cột | cột tồn tại trong frame được tham chiếu |
   | `Columns(of=..., min, max)` | chuỗi → [chuỗi]; tuple → list | tồn tại, không trùng, đúng số lượng |
   | `Date` | Timestamp/chuỗi/date → ngày đã normalize | parse được, không có timezone |
   | `Policy(choices)` | không | thuộc tập đóng; bool/None bị từ chối kèm danh sách hợp lệ |
   | `RuleQuote` | bỏ ngoặc bọc ngoài, gộp khoảng trắng | ≥12 ký tự, khớp nguyên văn RULEBOOK/README đã chuẩn hóa khoảng trắng |
   | `Cardinality` | không | `1:1`/`m:1`/`1:m` |

   Ràng buộc liên tham số khai báo trong spec: `same_length(left_on, right_on)`, `min_len(grain, 2)`, `single(order_key)`.

2. Một binder chung `bind_call(spec, args, kwargs, frames=None)` làm theo thứ tự:
   - khớp chữ ký;
   - báo tham số lạ (kèm gợi ý lọc DataFrame trước);
   - báo tham số thiếu;
   - chuẩn hóa và kiểm từng kiểu;
   - kiểm ràng buộc liên tham số.

   Binder **gom mọi lỗi** rồi trả về một `ToolContractError` duy nhất kèm chữ ký sinh từ spec. Dùng chung cho cả kiểm tĩnh (AST, khi chỉ có literal) lẫn lúc chạy (có frame thật). Bỏ phần chuẩn hóa ad hoc đang nằm trong từng method; method chỉ nhận đối số đã chuẩn hóa.

3. Từ spec sinh ra:
   - chữ ký trong system prompt;
   - một ví dụ gọi tự tạo cho mỗi tool, lấy từ `example` trong spec, không viết tay trong `prompts.py`;
   - JSON schema cho binding ở bước B;
   - thông báo lỗi.

   Thêm tool mới chỉ cần thêm spec và method tính toán.

4. Kiểm tĩnh dùng binder chung: không parse được AST thì để sandbox báo lỗi; có `**kwargs`/`*args` thì bỏ qua phần kiểm tham số thiếu (như hiện tại).

**Nghiệm thu T**
- Test sinh tự động từ spec (dạng property/table-driven), cho **mọi tool × mọi kiểu tham số**: dạng hợp lệ được chuẩn hóa đúng; tham số lạ, thiếu, policy ngoài miền, khóa sai kiểu, rule không khớp đều bị báo, và báo **tất cả cùng lúc**.
- Thêm một tool giả trong test (spec + method 3 dòng): prompt, schema, kiểm tĩnh và runtime đều hoạt động mà không sửa thêm chỗ nào. Đây là bằng chứng registry tổng quát.
- Kết quả tính toán của 4 tool không đổi so với test hiện có (debt, lot, events, merge; đổi tên cột, đảo dòng).
- Chạy lại `static_tool_errors` trên toàn bộ code thật trong `results/h200_*`: không có báo nhầm mới.
- Toàn bộ CPU suite đạt; lưu log vào `validation/`.

---

## B — P2: binding có cấu trúc và dispatch cục bộ

**Vấn đề:** model gần như không tự viết `tools.*` trong Python (0/92, rồi 1/103). Thêm prompt không đủ.

**Thiết kế:** với câu đủ điều kiện, **lượt code thứ nhất được thay bằng một lượt `bind`** (JSON có schema, vẫn tính là 1 trong 2 lượt code; không thêm model call). Hệ thống chạy tool cục bộ theo binding đó. Không đủ điều kiện hoặc binding hỏng thì quay về đường code hiện tại.

1. **Chọn câu đủ điều kiện (tất định, không theo ID):** classification thuộc nhóm có tool tương ứng (công nợ → `debt`; tồn theo lô → `lot_balance`; đếm sự kiện/đợt → `count_events`), **và** catalog có ứng viên cấu trúc phù hợp, xác định bằng `data_context`/semantic roles: bảng thanh toán có khóa nối với header; bảng có cặp cột sản phẩm+lô; bảng có khóa sự kiện kèm ngày. Không thỏa thì không bind. Ghi `log['bind']={'status':'not_eligible','reason':...}`.

2. **Stage `bind`** (9B, có thinking như `code`, budget token giữ như stage code). Prompt gồm câu hỏi, context hiện có, probe observations, spec của tool liên quan, và một ví dụ tự tạo. Output là JSON theo schema sinh từ `TOOL_SPECS`:
   ```text
   {tool, inputs:{param: {table, columns|column}}, filters:[{table, column, op: in|not_in|eq|between, values}],
    params:{policy..., cutoff|start|end}, rule_quote, reduce:{op, by?, k?, entity?}, output_type}
   ```
   - `filters` chỉ là phép lọc có cấu trúc; không nhận Python/SQL.
   - `reduce` là tập đóng nhỏ: `sum`, `count_rows`, `count_positive`, `top_k(by, k)`, `value_for(entity_column, entity)`, `list_where(column, op, threshold)`. Ngoài tập này thì đặt `reduce=null`.

3. **Validator cục bộ** (dùng binder của T cùng dữ liệu thật):
   - bảng/cột tồn tại;
   - giá trị filter **có thật trong cột** (đếm match giống `find_values`; giá trị không match thì báo, không bỏ qua im lặng);
   - kiểu ngày/số parse được;
   - rule khớp nguyên văn;
   - policy thuộc tập đóng.

   Mọi lỗi gom một lần. Tính hợp lệ không chứng minh ngữ nghĩa đúng: verifier vẫn phải kiểm tra.

4. **Dispatcher cục bộ** chạy trong sandbox như probe (dựng lệnh ở local, killable, ≤20 giây): áp filters → gọi tool qua registry → áp `reduce` → `answer()`. Execution có `tool_audit` passed hoặc failed như hiện tại, kèm `binding` đã chuẩn hóa và số dòng trước/sau mỗi filter.

5. **Rẽ nhánh sau bind:**
   - Binding hợp lệ, tool passed và có `reduce` → có candidate. Verify **một lần** như hiện tại, và verifier thấy binding + audit.
   - Binding hợp lệ, tool passed nhưng `reduce=null` → lượt 2 là code bình thường, namespace có sẵn `BOUND` (DataFrame kết quả tool đã audit) để model chỉ viết phần rút gọn.
   - Binding lỗi hoặc tool failed → lượt 2 là code bình thường, feedback là lỗi binder gom đủ. Không chạy lại phép tính không có kiểm tra để lách một audit đã fail.
   - Tổng vẫn ≤2 lượt sinh và ≤1 verify; deadline 300 giây giữ nguyên.

6. **Log và báo cáo:** `bind.status` ∈ {not_eligible, invalid, tool_failed, dispatched}. Analyzer `tools/analyze_probe_run.py` (hoặc một analyzer mới) báo số câu eligible / bound / passed / failed / reduce=null, kèm denominator, và outcome theo từng nhóm.

**Nghiệm thu B (CPU/mock trước, GPU sau)**
- **End-to-end bằng LLM giả lập trên tiến trình sandbox thật:** câu công nợ, tồn lô và đếm đợt thực sự dispatch đúng tool, có audit passed và đúng đáp án tính tay. Payment một-nhiều không bị nhân tổng. Lô tính theo sản phẩm+lô. Sự kiện nhiều dòng chi tiết đếm distinct.
- **Đổi tên bảng/cột, đảo dòng, đổi mã giả, thêm một ngành mới tự tạo:** binding đúng thì kết quả bất biến; thiếu hoặc mơ hồ thì `not_eligible`/`invalid`, không ép tool và không trả 0.
- Giá trị filter không tồn tại, rule bịa, policy sai, `reduce` ngoài tập: đều bị chặn ở validator, và feedback ở lượt 2 chứa đủ lỗi.
- Mock100 tự tạo: 100 dòng/log, 0 lỗi. Có bài kiểm chứng minh tối đa 2 lượt sinh + 1 verify.
- **GPU (một run, sau khi T+B đạt CPU):** `h200.sh all` vào thư mục mới. Báo cáo:
  - correct/wrong/abstain, PA;
  - số eligible/bound/passed/failed;
  - outcome nhóm debt/inventory/delivery;
  - peak VRAM, cleanup.

  Không đặt chỉ tiêu PA hay tỉ lệ dùng tool để ép kết quả.

---

## V — 4B verifier chính xác hơn

### V0 — Bộ đo verifier phát lại được (làm ngay, song song với T)

Không cần chạy cả pipeline để đánh giá verifier.

1. `tools/build_verifier_set.py`: trích từ log các run có sẵn mỗi lượt verify, gồm (câu hỏi, context, code, execution, audit, probe, verdict cũ) và nhãn đúng/sai **gắn offline** từ gold. Hiện có khoảng 82 mẫu từ hai run H200. Đây là dữ liệu đánh giá; không đưa nội dung câu nào vào prompt.
2. `tools/replay_verifier.py`: gửi lại **chỉ stage verify** của 4B (qua `h200.sh` hoặc server Colab) với prompt hoặc chính sách mới, trên các candidate cố định. Báo:
   - confusion matrix; precision/recall của `fix`; tỉ lệ báo nhầm;
   - điểm mô phỏng theo từng chính sách (như bảng trong `analysis/verifier_4b_20261103.md`).

   Chạy 3 seed để thấy dao động; phương án mới chỉ thắng khi tốt hơn ở cả 3 seed.
3. Mở rộng tập đo (cần người dùng đồng ý dùng H200): chạy riêng stage code trên các câu train **ngoài samples100**. Cùng 30 doanh nghiệp, nên phải ghi rõ đây không phải holdout doanh nghiệp. Thêm doanh nghiệp tổng hợp ở mục D. Mục tiêu khoảng 300–500 candidate có nhãn.

### V1 — Prompt và đầu ra verify chuyên biệt

1. **Context gọn riêng cho verifier**, thay cho full system prompt:
   - câu hỏi, as_of, time_hints;
   - **chỉ các mục rulebook liên quan** (chọn theo category/tags và các từ khóa trong code/câu hỏi; luôn kèm mục định nghĩa chung về trạng thái/ngày);
   - schema của các bảng/cột mà code thực sự dùng;
   - code; stdout evidence; answer; probe; binding/audit nếu có.

   Mục tiêu: prompt verify ≤ 6k token (hiện trung vị 14.9k).
2. **Mô tả hành vi helper tự sinh:** với mỗi helper mà code gọi (`valid_orders`, `status_kind`, `Periods`…), đưa docstring cùng tóm tắt hành vi chạy thật trên dữ liệu của câu (ví dụ những status nào được giữ hay bỏ, lấy từ execution evidence). Lý do: 4B hiện báo nhầm "không lọc status" vì không thấy helper làm gì. Không viết tay theo cửa hàng.
3. **Đầu ra dạng checklist có bằng chứng:**
   ```text
   {checks:[{name: period|status|grain|join|unit|filter|output_type, status: pass|fail|unclear,
             code_quote, rule_quote}], verdict: ok|fix|uncertain}
   ```
   Kiểm cục bộ:
   - `fail` phải có `code_quote` xuất hiện nguyên văn trong code, và `rule_quote` khớp rulebook (nếu viện dẫn luật). Không thỏa thì hạ thành `unclear`.
   - `verdict` tính **tất định** từ các check: có `fail` hợp lệ thì `fix`; chỉ có `unclear` thì `uncertain`; không thì `ok`. Không lấy verdict model tự ghi.
4. Bỏ danh sách "frequent errors" khỏi prompt verify. Thêm hai câu: "audit rỗng nghĩa là không dùng tool, không phải lỗi" và "chỉ báo fail khi chỉ ra được dòng code sai".
5. Giữ thinking của 4B, cap 2048, sampling cố định như hiện tại. Không tăng budget để bù prompt dài.

**Nghiệm thu V1:** replay trên V0 (3 seed), so với prompt hiện tại:
- tỉ lệ báo nhầm `fix` trên candidate đúng giảm rõ;
- recall `fix` trên candidate sai không giảm quá 10 điểm phần trăm;
- `ok`-sai không tăng.

Có test CPU cho: kiểm `code_quote`/`rule_quote`, verdict tính tất định, chọn mục rulebook, giới hạn độ dài.

### V2 — Chính sách sau verdict

Thử bằng mô phỏng trên V0, sau đó một run GPU:
- (a) hiện tại;
- (b) `fix` → abstain;
- (c) `fix` → sửa, chỉ nhận bản sửa nếu **trùng đáp án gốc**, ngược lại abstain;
- (d) `uncertain` → giữ candidate nếu không có tín hiệu nghi ngờ nào (0/rỗng/không hữu hạn), ngược lại abstain.

Mọi phương án giữ tối đa 1 verify. Phương án "verify lại bản sửa" cần **người dùng đồng ý** vì vượt ràng buộc 1 verify, và phải đo latency.

**Nghiệm thu V2:** chọn chính sách có điểm mô phỏng cao nhất ổn định qua 3 seed. Sau đó một run GPU 100 câu vào thư mục mới, báo PA và tách theo đường code.

### V3 — Fine-tune 4B làm verifier (sau V1/V2, nếu còn thời gian)

LoRA trên Colab A100. Dữ liệu là các candidate có nhãn từ V0.3 cùng doanh nghiệp tổng hợp. Train và eval tách theo doanh nghiệp tổng hợp. Đầu ra vẫn là checklist của V1. Chỉ dùng khi replay cho thấy cải thiện trên phần eval chưa dùng để train. Weights gộp LoRA vẫn là 4.66B tham số.

---

## D — Doanh nghiệp tổng hợp (hỗ trợ B và V)

`validation/synthetic_shops.py`: sinh 10–20 cửa hàng với ngành mới, tên bảng/cột tiếng Việt khác nhau, trạng thái và đơn vị khác nhau. Có header/payment một-nhiều, tồn theo lô, phiếu giao nhiều dòng. Đáp án tính bằng code tất định độc lập với tools. Mỗi cửa hàng có một rulebook nhỏ tự viết. Dùng cho test B, cho tập đo V0 và làm hàng rào regression. Không dùng dữ liệu public.

## Thứ tự và mốc

| Ngày (gợi ý) | Việc | Mốc |
|---|---|---|
| 04/11 | T + V0.1–V0.2 | CPU suite đạt; verifier set 82 mẫu |
| 05–06/11 | B + D | CPU/mock đạt |
| 06/11 | Replay V1 (chỉ 4B) | Bảng confusion 3 seed |
| 07/11 | Một run GPU: T+B+V1+chính sách V2 đã chọn | Báo cáo đầy đủ |
| 08/11+ | P3, V3/fine-tune nếu còn thời gian; đo độ tất định (2 run cùng source, |ΔPA| ≤ 0.03) | Trước đóng băng Docker 16/11 |

Sau mỗi bước: cập nhật STATUS/AGENT_FLOW/HANDOFF bằng số thật; bước nào chưa đạt thì ghi là đang dở.

## Prompt gợi ý cho Codex

> Đọc khoa/PLAN_TOOLS_VERIFIER.md, HANDOFF.md, STATUS.md, AGENT_FLOW.md và hai file analysis/h200_p0_p1_20261103.md, analysis/verifier_4b_20261103.md, rồi đọc source liên quan (datamate/verified_tools.py, agent.py, sandbox.py, prompts.py, probes.py, contracts.py). Làm lần lượt T → B, làm V0 song song, rồi V1 → V2 theo đúng tiêu chí nghiệm thu. Mỗi bước phải đạt CPU/mock và cập nhật tài liệu bằng số thật. Giữ ràng buộc: chỉ sửa trong khoa/, không đọc gold khi inference, không logic theo ID/doanh nghiệp, không dùng public để phát triển, giữ 2 code + 1 verify, 300 giây, cấu hình GPU và hai checkpoint. Chạy GPU chỉ qua `h200.sh all` vào thư mục mới. Không commit/push.
