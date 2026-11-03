# Flow agent DataMate

Cập nhật 2026-11-03. Có hai phần:

- **Flow hiện tại**: đúng theo source `datamate/agent.py` lúc viết. Run thật gần nhất là [qwen100_20261103_025723_858118](analysis/qwen100_20261103_025723_858118.md): 40/17/43, PA 0.23.
- **Flow đích**: người dùng đã chốt; Codex cần hiện thực theo [HANDOFF.md](HANDOFF.md).

Hai model: **Qwen3.5-9B** (coder, port 8000) và **Qwen3.5-4B** (verifier, port 8001). BF16, temperature 0, seed 0, thinking tắt ở mọi bước. Không thêm model thứ ba.

---

## 1. Flow hiện tại (sẽ thay)

```
run.py: gom câu theo business_id; 6 business chạy song song (thread), câu trong một business chạy tuần tự.
  Mỗi business: load_business (pickle precache) -> Profiler (cache) -> Sandbox (worker giữ bảng trong RAM).
  Mỗi câu: tối đa 300 giây (--time_budget); ghi submission + log ngay sau mỗi câu.

agent.solve(question):
 [0] Python: classify (category, difficulty, type hint, SOP), parse_time_expr (gợi ý kỳ),
     profiler.context (bảng/cột/kiểu/mẫu/date bounds/mentions), examples_for(tags)
     -> context 10–20k token gửi kèm MỌI lời gọi model; system prompt = rulebook runtime + API + chữ ký helper.
 [1] 9B  'plan'        : kế hoạch ≤8 bullet.
 [2] 4B  'plan_verify' : {"ok","issues"}; bác -> 9B sửa plan 1 lần -> 4B duyệt lại; vẫn bác -> đi tiếp kèm issues.
 [3] Vòng code A (1+5 = 6 lượt, câu hard chừa 1 lượt cho B):
       9B 'code' -> sandbox.run (≤20 giây)
         lỗi / không gọi answer() -> feedback lỗi -> lượt tiếp
         có answer -> [4] 4B 'verify' {"verdict":"ok|fix","issues","confidence"}
               fix -> feedback -> lượt tiếp ; ok -> ứng viên A, thoát vòng
       Review sai schema -> 4B sửa format 1 lần; bị cắt ở max_tokens -> salvage (verdict fix => 'fix').
 [5] need_b = hard OR không có A OR A = 0/[]/NaN
       không cần: confidence(A) > 0.5 -> trả lời, ngược lại abstain
       cần: 9B 'candidate_b' -> execute -> 4B verify -> 4B 'select' A/B/none -> confidence > 0.5 -> trả lời
 [6] validate_prediction -> ghi submission/log. Hết giờ ở bất kỳ đâu -> abstain.
```

Token output hiện tại: plan 1024, plan_verify 512, verify 1024, select 768, code/B 4096.

Vấn đề đo được (chi tiết trong file phân tích):

- 9B tự viết pandas sai nghiệp vụ: 49/100 câu không lần nào ra đáp án đúng; doanh thu 0/7.
- 4B bác 47/88 đáp án đúng và duyệt 22/111 đáp án sai; 46 review bị cắt.
- Plan/plan_verify tốn 21% thời gian, 4B bác 70/100 plan mà không cải thiện kết quả.
- 18 câu hết giờ. Wall time 2799 giây/100 câu.

---

## 2. Flow đích (đã chốt với người dùng)

Nguyên tắc: **LLM hiểu câu hỏi, code đã kiểm chứng làm phép tính** (OceanBase DataPilot). Pipeline sinh code vẫn giữ làm đường dự phòng cho câu lạ, ngành mới và loại câu chưa có hàm. **Bỏ bước plan và duyệt plan.**

```
Mỗi business (1 lần, cache cạnh pickle loader):
 [S] Lớp ngữ nghĩa (datamate/semantic.py): ánh xạ bảng/cột thô -> view chuẩn
     orders, lines, payments, imports, products, inventory, price_history, customers ...
     Ánh xạ: luật theo tên cột/kiểu (col_key) + README; chỉ khi luật không chắc thì 1 lời gọi 9B 'schema_map'
     (strict JSON). Python KIỂM CHỨNG trước khi dùng: mã đơn duy nhất ở header; join lines->orders ≥95%;
     tổng tiền dòng ≈ tổng tiền hàng header (nếu có cột này); cột ngày parse được; status_kind phủ ≥95% giá trị.
     Vai trò nào không đạt -> đánh dấu thiếu; metric cần vai trò đó không chạy đường nhanh.

Mỗi câu:
 [0] Python: classify + parse_time_expr (mốc thời gian quy đổi SẴN ra ngày cụ thể) + context rút gọn.

 ĐƯỜNG NHANH (khi category thuộc tập metric đã có hàm và view cần thiết hợp lệ)
 [F1] Ý định, 2 ứng viên độc lập (tinh thần CHASE-SQL):
        a) parse_intent_rules(question, as_of)  – parser luật, tất định
        b) 9B 'intent' – strict JSON schema, output ~100 token
      Intent = {metric, period, compare_to, filters{product, group, customer, staff, shift, channel,
                pay_method, status}, k, rank_by, unit, output_type}
 [F2] a == b -> chạy hàm. a ≠ b hoặc thiếu một bên -> 4B 'intent_verify' chọn a/b/none (so với câu hỏi, ngắn).
      none -> sang ĐƯỜNG SINH CODE.
 [F3] metrics.run(intent, views, P) -> đáp án đúng kiểu
      Thiếu vai trò dữ liệu, kỳ hoàn toàn ngoài khoảng dữ liệu -> unanswerable có lý do (theo rulebook).
      Hàm báo lỗi/không áp dụng -> sang ĐƯỜNG SINH CODE.
 [F4] Câu hard hoặc kết quả nghi ngờ (0, rỗng, NaN, % vô lý) -> chạy thêm ĐƯỜNG SINH CODE làm ứng viên B;
      khớp -> trả lời; lệch -> 4B 'select' theo bằng chứng (ưu tiên đường nhanh nếu 4B không chọn được).

 ĐƯỜNG SINH CODE (dự phòng; bỏ plan)
 [C1] 9B 'code': code bắt đầu bằng comment `# PLAN:` ≤6 dòng (bảng/cột, kỳ = ngày cụ thể từ time_hints,
      bộ lọc, luật rulebook, kiểu output); bắt buộc dùng P.*/valid_orders/count_orders/... thay vì tự tính.
 [C2] sandbox.run ≤20 giây. Lỗi / không có answer -> 9B sửa (tính vào ngân sách 1+5).
 [C3] 4B 'verify' code + output. Schema: issues tối đa 2, mỗi issue ≤200 ký tự; max_tokens 384.
      - ok + confidence > 0.5 -> ứng viên.
      - fix -> 9B sửa; TỐI ĐA 2 lần sửa do 4B yêu cầu mỗi câu (lỗi runtime không tính vào giới hạn này).
      - Review hỏng/bị cắt sau 1 lần sửa format -> KHÔNG coi là fix; ứng viên 'chưa duyệt' (chỉ dùng khi
        một ứng viên độc lập khác cho cùng đáp án).
 [C4] CHASE như cũ: B chỉ khi hard/nghi ngờ/không có A; 4B 'select'.

 [6] validate_prediction -> ghi submission + log (đường nào, intent, view mapping, code, verdict, thời gian).
```

### Ngân sách và token (đích)

| Bước | Model | max_tokens |
|---|---|---:|
| schema_map (mỗi business, chỉ khi cần) | 9B | 1024 |
| intent | 9B | 256 |
| intent_verify / select | 4B | 256 |
| code / candidate_b | 9B | 3072 |
| verify | 4B | 384 |

- Code budget giữ **1 + 5 = 6 lượt sinh code** mỗi câu, gồm B. Lời gọi intent không tính vào 6 lượt này.
- Mỗi câu 300 giây. Đường nhanh kỳ vọng < 15 giây/câu.

### An toàn khi rulebook khác split

Rulebook public khác train, và private có thể khác nữa. Hàm metric hiện thực luật theo rulebook **public** (bản đầy đủ hơn). Mỗi metric khai báo các dòng rulebook nó phụ thuộc (ví dụ "Đơn tính vào doanh thu", "Tỉ lệ đơn huỷ"). Lúc chạy:

- So nội dung dòng đó trong rulebook runtime với các bản đã biết (train/public).
- Khác cả hai thì **tắt đường nhanh cho metric đó**, quay về sinh code (rulebook vẫn nằm trong system prompt).

Không hard-code theo business_id hay question id.

### Vai trò 4B sau thay đổi

4B không còn duyệt plan. Nó làm 3 việc ngắn:

- `intent_verify`: JSON nào khớp câu hỏi.
- `verify`: code của đường dự phòng.
- `select`: chọn giữa các ứng viên.

---

## 3. Phần không đổi

- Loader/cleaning, cache pickle theo business (`CACHE_VERSION`), profiler cache, sandbox (Linux fork từ worker giữ bảng), helpers, answer()/unanswerable(), evaluator, resume.
- run.py: 6 worker, inflight 6, ghi submission + fsync từng câu, dừng batch khi server chết.
- Hạ tầng GPU: KV tuyệt đối 9B 6 GiB / 4B 1.5 GiB, prefill 2048, `--language-model-only`, `VLLM_USE_FLASHINFER_SAMPLER=0`, PATH có venv/bin. Xem [STATUS.md](STATUS.md).

## Cập nhật source sau T1 (2026-11-03)

Phần flow hiện tại ở §1 trước đây là lịch sử run025723. Source mới đã bỏ plan/plan_verify: context → code A → execution → verify ngắn → B/select nếu cần. Payload không có plan. Tối đa2 lần sửa do4B yêu cầu; runtime errors vẫn nằm trong tổng6 code attempts. Reviewer được thử sửa format1 lần, bị cắt/lỗi tiếp thì đánh dấu unreviewed, không chuyển thành fix. Candidate unreviewed chỉ dùng nếu B sinh độc lập cho cùng answer; khác/không có B thì abstain. Không salvage selector bị cắt. Token mới code/B3072, verify384, select256. Nghiệm thu CPU:58 tests đạt; mock100 đủ100 logs/submission,0 event plan/plan_verify,wall337.547giây. Chưa chạy GPU bản này; §2 là đặc tả T2/T3 còn đang triển khai.

## Mốc T2 đã nghiệm thu bằng CPU

build_views ánh xạ bằng tên cột/README, xử lý continuation trong file/sheet và loại footer, audit orders/lines rồi cache .semantic-v1.pkl. intent_rules + metrics dùng rulebook runtime, kỳ theo Periods, helper làm tròn/trạng thái, các filter và xếp hạng. Nhóm1 train:1923 đúng/1977 parse/2009 tổng (accuracy97.2686%, coverage98.4072%). Public:555 parse/606 tổng nhóm1, không gold;30+14 business có report, không error. Các role thiếu vẫn có thể khiến metric NotApplicable/unanswerable đúng phạm vi; chưa đo Qwen cho đường mới. Chi tiết trong validation/metrics_train.json và metrics_public.json; T3 tiếp theo sẽ đưa đường này vào agent.
