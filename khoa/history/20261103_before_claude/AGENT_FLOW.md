> Bản lưu trước khi bàn giao Claude ngày 2026-11-03. Chỉ để tra lịch sử; đọc HANDOFF.md hiện hành ở thư mục khoa/ để tiếp tục.

# Flow agent DataMate

> **Run H200 mới nhất đã hoàn tất (2026-11-03): 100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](../../analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

## Phần bổ sung đang chạy: context khóa/grain, tools và probe

Source mới đã tích hợp cả ba hướng. **146/146 CPU tests đạt (20,570 giây)**; mock100 hoàn toàn synthetic có **100 rows/logs, 0 lỗi (20,781 giây)**. Chưa chạy model thật cho bản mới. Xem [CONTEXT_TOOLS_PROBE.md](../../CONTEXT_TOOLS_PROBE.md) để đọc đầy đủ contract và evidence.

```text
Fast path hiện có -> nếu trả trực tiếp thì kết thúc (không probe)
Fallback / cần code đối chiếu -> structural context đo toàn bộ dòng, cache theo business
 -> 9B probe không thinking, <=1 request, <=3 checks, <=512 output token
 -> validator + dispatcher local trong killable sandbox, <=5 giây tổng
 -> 9B code nhận observations và namespace tools
 -> sandbox: audit grain/cardinality/ngày/phép tính, lỗi hợp đồng chặn answer
 -> 4B verify nhận execution.tool_audit và probe observations
 -> tối đa một lần sửa theo budget code còn lại -> validate/ghi kết quả
```

Mặc định vẫn 2 lượt code / 1 verify / 300 giây mỗi câu; probe không trừ lượt code. GPU và token/thinking budget của code/verify giữ nguyên. Metadata khóa duy nhất không tự chứng minh grain nghiệp vụ; tool audit đạt không chứng minh chọn đúng điều kiện câu hỏi. Các snapshot cũ dưới đây cần đọc cùng bổ sung này.

> Cập nhật sau run100 (2026-11-03): H200 có profile riêng **KV 11/8 GiB**, smoke peak **29.05/17.26 GiB**; Colab giữ nguyên GPU config. Đã thêm grounding entities/shift/calendar và policy đối chiếu thận trọng; **117/117 CPU tests đạt**. Chưa đo PA của bản logic mới; PA 0.48 là run trước các sửa này. Chi tiết nguyên nhân, thay đổi, giới hạn và kế hoạch tránh overfit: [IMPROVEMENT_PLAN.md](../../IMPROVEMENT_PLAN.md). Các snapshot cũ dưới đây giữ làm lịch sử.

> Trạng thái mới nhất 2026-11-03: **H1-H4 hoàn tất**. H200 train100: **66 đúng / 18 sai / 16 abstain, PA 0.48**, inference 1474.328 giây. Đỉnh VRAM 9B **24.23 GiB**, 4B **10.76 GiB**, trần mỗi model 30 GiB; đã dừng hai server, dọn remote và tunnel. **107/107 test CPU** đạt. Xem [phân tích đầy đủ](../../analysis/h200_train100_bounded_20261103.md) và [receipt](../../validation/h200_acceptance.json). Các mục ghi đang chạy/chưa kiểm bên dưới là nhật ký mốc cũ; bước tiếp theo là P1 và bảo vệ fast khi selector mâu thuẫn, chưa triển khai.

Cập nhật 2026-11-03, khớp source `datamate/agent.py` sau T1–T3 và các sửa ngày 2026-11-03. Các thay đổi normalize/thinking/2 lượt code chưa chạy GPU; run trước normalize/thinking đạt 52/1/47 (PA 0.51, run075509). Run flow cũ [qwen100_20261103_025723_858118](../../analysis/qwen100_20261103_025723_858118.md) (40/17/43, PA 0.23) dùng flow cũ ở §4.

Hai model: **Qwen3.5-9B** (coder, port 8000) và **Qwen3.5-4B** (verifier, port 8001). BF16, thinking **chỉ bật khi 9B sinh code và 4B verify** (temperature 0.6, top_p 0.95, top_k 20, seed 0; vLLM `--reasoning-parser qwen3`), các bước khác tắt thinking, temperature 0. Không thêm model thứ ba. Run075509 dùng thinking tắt, temperature 0.

Nguyên tắc: **LLM hiểu câu hỏi, code đã kiểm chứng làm phép tính.** Câu có hàm metric thì đi đường nhanh. Câu lạ, ngành mới hoặc loại câu chưa có hàm thì đi đường sinh code (dự phòng). Parser không chắc thì trả `None` để chuyển sang sinh code, không đoán.

---

## 1. Chuẩn bị (mỗi business một lần, `run.py`)

```
Gom câu theo business_id; 6 business chạy song song (thread), câu trong một business chạy tuần tự.
  load_business  : CSV/Excel/SQLite -> bảng sạch (cache pickle, CACHE_VERSION)
  build_views    : LỚP NGỮ NGHĨA (datamate/semantic.py), cache <pkl>.semantic-v1.pkl, tự build lại khi source đổi
                   ánh xạ cột thô theo luật tên cột (col_key) + mô tả trong README -> view chuẩn:
                   orders, lines, products, customers, payments, returns, staff_names (mã NV -> tên)
                   audit: mã đơn duy nhất ở header; join lines->orders >=95%; ngày parse >=95%;
                          trạng thái nhận diện >=95%; Σ tiền dòng ≈ tiền hàng header >=95% (nếu có)
                   vai trò không đạt -> đánh dấu trong views.report; metric cần vai trò đó không chạy
  Profiler, Sandbox (Linux: worker giữ bảng + fork mỗi lần chạy) -> phục vụ đường sinh code
  Agent(views=...)
```

## 2. Mỗi câu (tối đa 300 giây, `Agent.solve`)

```
[0] Python: classify (category, difficulty, tags), parse_time_expr (mốc thời gian -> ngày cụ thể),
    context đầy đủ cho đường sinh code; context rút gọn (câu hỏi, as_of, time_hints, view/cột/giá trị,
    mentions) cho intent/intent_verify.

[1] ĐƯỜNG NHANH (_fast_path) — chỉ thử khi đủ 3 điều kiện:
      - views.orders và views.lines đạt audit
      - supported_question(): không chứa chủ đề chưa có hàm (công nợ, tồn kho, nhập hàng, NCC, giá,
        lãi/lợi nhuận, lô/hạn dùng, giao hàng, địa chỉ khách, lý do huỷ, hàng không bán được...)
      - category (của câu gốc HOẶC câu đã chuẩn hoá) ∈ {revenue, cancel, order_count, avg_order,
        qty_sold, top_k, customer_rank, general, staff, pharmacy}

 [F0] 9B 'normalize' (không thinking, greedy, max 192 token, JSON {"question"}): viết lại câu hỏi sang
      tiếng Việt chuẩn có dấu, bung viết tắt/teencode/phương ngữ/lỗi gõ; giữ nguyên số, ngày, mã, tên.
      Bản viết lại bị loại nếu làm mất bất kỳ dãy số nào của câu gốc, bị cắt, hoặc JSON sai.
      Câu chuẩn hoá cũng phải qua supported_question() (ví dụ "ncc" -> "nhà cung cấp" sẽ bị chặn).

 [F1] Hai ứng viên intent độc lập:
        a) parse_intent_rules trên câu GỐC; nếu không ra thì trên câu ĐÃ CHUẨN HOÁ
           (log intent_rules_source = original | normalized). Luật tất định, không theo business.
        b) 9B 'intent' trên câu GỐC (không thinking, max 256 token, few-shot 16 câu train không có đáp án),
           để hai ứng viên vẫn độc lập với bước chuẩn hoá
      Intent = {metric, period, compare_to, filters{product, group, customer, customer_group, staff,
                shift, channel, pay_method, status, size, gender, prescription, active_ingredient, ...},
                k, rank_by, unit, output_type, operation(total|share|growth|difference|trend|list),
                periods, threshold, threshold_op, splits}
      9B bị cắt ở max_tokens hoặc JSON sai -> coi như không có intent LLM.

      Trước F2: grounding name/code duy nhất trong runtime views, shift canonical, kiểm calendar;
      intent không hợp lệ bị loại, log giữ cả raw và grounded.

 [F2] a ≡ b               -> dùng (intent_choice = agreement)
      a ≠ b / thiếu một bên -> 4B 'intent_verify' chọn rules | llm | none (max 256 token)
      none / cả hai rỗng    -> ĐƯỜNG SINH CODE

 [F3] metrics.run(intent, views, Periods, rulebook)
      - rulebook runtime khác bản train/public đã biết ở dòng metric phụ thuộc -> NotApplicable
      - thiếu vai trò dữ liệu, thuộc tính chưa hiện thực, kiểu output không hợp lệ -> NotApplicable
      - kỳ hoàn toàn ngoài khoảng dữ liệu, thiếu dữ liệu bắt buộc -> unanswerable có lý do
      NotApplicable / exception -> ĐƯỜNG SINH CODE

 [F4] Có đáp án:
      - câu thường                                           -> TRẢ LỜI  (path = fast)
      - câu hard, hoặc nghi ngờ (0, [], NaN, tỉ trọng ngoài 0–100) -> chạy thêm đường sinh code
        làm ứng viên đối chiếu (path = fast+code; vòng A không trừ lượt cho B, không sinh B):
            code cùng đáp án            -> trả đáp án nhanh (corroboration = fast_and_code)
            code abstain / lỗi          -> chỉ giữ fast không đáng ngờ; 0/rỗng chưa xác nhận -> abstain
            lệch                        -> giữ fast chỉ khi 2 intent grounded đồng ý và đáp án không đáng ngờ;
                                           trường hợp khác abstain, không gọi selector để bỏ phiếu
        Hết giờ đối chiếu -> giữ fast không đáng ngờ; số 0/rỗng chưa xác nhận -> abstain.

[2] ĐƯỜNG SINH CODE (_code_path, dự phòng): tối đa 2 lần sinh code, 4B verify đúng 1 lần
    Trước code: structural context cache theo business -> 9B probe <=1 request/3 checks,
        không thinking, 512 token -> validate -> dispatcher sandbox <=5 giây -> observations.
        Plan hỏng/bị cắt hoặc execution timeout -> ghi unavailable, không lặp probe.
        Không tính probe vào 2 lượt code; toàn bộ vẫn nằm trong 300 giây.
    Namespace tools.merge/debt/lot_balance/count_events kiểm hợp đồng và trả tool_audit;
        contract failed chặn answer, kể cả code đã bắt lỗi. Verify xem audit và observations.
    9B 'code' (THINKING, max 3072 + 4096 token): mở đầu `# PLAN:` ≤6 dòng; bắt buộc dùng P.*,
        valid_orders, count_orders... -> sandbox.run (≤20 giây)
    Lần 1:
      lỗi / không gọi answer()  -> lần 2 với lỗi làm feedback
      có đáp án -> 4B 'verify' (THINKING, max 384 + 2048 token, 1 lời gọi, không sửa format)
          ok + confidence > 0.5 -> TRẢ LỜI
          fix                   -> lần 2 với issues của 4B làm feedback
          hỏng / bị cắt         -> KHÔNG CÓ KẾT QUẢ (code_fallback = Verifier output unusable)
    Lần 2:
      lỗi / không có đáp án      -> KHÔNG CÓ KẾT QUẢ (code_fallback = No result after code attempts)
      có đáp án sau khi 4B đã verify ở lần 1 -> TRẢ LỜI không verify lại (verdict = repaired)
      có đáp án mà chưa verify lần nào (lần 1 lỗi) -> 4B verify: ok -> TRẢ LỜI; fix/hỏng -> không có kết quả
    Không còn candidate_b và select trong đường code.

[3] validate_prediction -> ghi submission + fsync + log mỗi câu
    (path, intent_rules, intent_llm, intent_choice, selected_intent, views_report, fast_answer,
     fast_evidence, code_candidates, verdict, thời gian từng lời gọi).
    Hết 300 giây ở bất kỳ đâu -> abstain. Server model chết -> dừng batch, giữ các câu đã ghi.
```

## 3. Ngân sách, vai trò model, an toàn rulebook

| Bước | Model | Thinking | max_tokens (trả lời + suy nghĩ) | Ghi chú |
|---|---|---|---:|---|
| normalize | 9B | tắt, greedy | 192 | Mỗi câu đủ điều kiện đường nhanh |
| intent | 9B | tắt, greedy | 256 | |
| intent_verify | 4B | tắt, greedy | 256 | Chỉ khi rules ≠ llm |
| code | 9B | **bật** | 3072 + 4096 | Tối đa 2 lần mỗi câu |
| verify | 4B | **bật** | 384 + 2048 | Tối đa 1 lần mỗi câu |
| select | 4B | tắt, greedy | 256 | Giữ schema để tương thích/smoke; router mới không gọi khi fast/code lệch |
| schema_map | 9B | — | 1024 | **Chưa hiện thực**: ánh xạ hiện chỉ bằng luật + README |

Thinking (`llm.THINKING_STAGES`) dùng temperature 0.6, top_p 0.95, top_k 20, seed 0 theo model card; các bước khác temperature 0. vLLM chạy `--reasoning-parser qwen3` để grammar JSON chỉ áp lên phần trả lời. Suy nghĩ bị cắt ở max_tokens thì phần trả lời rỗng (`finish_reason = length`). Nội dung suy nghĩ ghi vào `llm_info.reasoning` của từng event. `run.py --no_thinking` / `start_servers.py --no_thinking` tắt thinking ở mọi bước.

**Bộ nhớ.** KV cấp tuyệt đối (9B 6 GiB = 176.662 token, 4B 1.5 GiB = 44.165 token, đo ở run075509), nên prompt/suy nghĩ dài hơn không làm tăng VRAM; vLLM chỉ xếp hàng hoặc preempt request. Worst-case đo được: code 20.1k + 7.2k = 27.3k token (6 request vừa KV 9B cùng lúc); verify 19.9k + 2.4k = 22.3k (KV 4B chứa trọn 1 request, prefix chung giúp chạy 2–3 song song). Mọi stage ≤ `max_model_len` 32768; nếu vLLM vẫn trả 400 vượt context, client tự giảm `max_tokens` đúng một lần (`clamped_max_tokens` trong log).

Vai trò 4B: `intent_verify`, `verify` code dự phòng (1 lần), `select` khi đường nhanh và code lệch.

**An toàn khi rulebook khác split.** Hàm metric hiện thực luật theo rulebook public. Mỗi metric khai báo các dòng rulebook nó phụ thuộc (`rule_variants.py`). Lúc chạy, dòng đó trong rulebook runtime được so với các bản train/public đã biết: khác cả hai thì metric trả `NotApplicable` và câu đi đường sinh code (rulebook vẫn nằm trong system prompt). Biến thể đã biết giữa train/public là tham số của hàm. Không hard-code theo business_id hay question_id.

## 4. Lịch sử: flow cũ (run025723, đã thay)

`plan` (9B) → `plan_verify` (4B, sửa plan 1 lần) → vòng code 6 lượt với `verify` 1024 token → B/select. Vấn đề đo được:

- 9B tự viết pandas sai nghiệp vụ: 49/100 câu không có lần execute đúng; doanh thu 0/7.
- 4B bác 47/88 đáp án đúng, duyệt 22/111 đáp án sai; 46 review bị cắt.
- Plan/plan_verify tốn 21% thời gian model; 4B bác 70/100 plan mà không cải thiện kết quả.
- 18 câu hết giờ; wall 2799 giây/100 câu.

## 5. Phần không đổi

- Loader/cleaning, cache pickle theo business, profiler cache, sandbox, helpers, answer()/unanswerable(), evaluator, resume.
- run.py: 6 worker, inflight 6, ghi submission + fsync từng câu, dừng batch khi server chết.
- Server model có thể ở xa (H200 qua SSH tunnel, key qua `LLM_API_KEY`); agent vẫn gọi `127.0.0.1:8000/8001`. Xem [H200_SETUP.md](../../H200_SETUP.md).
- Hạ tầng GPU: KV tuyệt đối 9B 6 GiB / 4B 1.5 GiB, prefill 2048, `--language-model-only`, `VLLM_USE_FLASHINFER_SAMPLER=0`, PATH có venv/bin. Xem [STATUS.md](../../STATUS.md).

Kiểm chứng CPU và số liệu xem ở [STATUS.md](../../STATUS.md) mục "Kiểm chứng trên CPU".

## Remote transport (2026-11-03)

Agent/sandbox/data/output ở local; H200 chỉ có service và weights chung. Người dùng cho phép nội dung prompt vào RAM/GPU qua SSH. `LLM_REDACT_IDENTIFIERS=1` thay tên nhạy cảm trong messages và schema trước gửi, khôi phục output ở local. Server tắt request logs; alias không phải biện pháp che dữ liệu khỏi quản trị viên. Watchdog ở local đo PID host của từng process family, dừng nếu >=30 GiB hoặc không đo được. Giữ KV 6/1.5 GiB; giới hạn mới chừa 2 GiB trên card 32 GiB. H1: 106 CPU tests, mock100 100/100, 0 lỗi, 70.047 giây. H3/H4 chưa chạy; xem STATUS/H200_SETUP.

## Cập nhật kiểm chứng H200 (2026-11-03, sau giới hạn thinking)

H1: 107/107 CPU tests đạt, 12.850 giây; mock100 trước đó đủ 100 rows/logs, 0 lỗi, 70.047 giây. H2: môi trường/compiler portable sẵn sàng, khoảng 37G; không sửa hệ thống bằng apt. H3: warmup 6 stage **đạt trong 60.719 giây**, tất cả finish_reason=stop; code 4095 và verify 2047 reasoning tokens. Lỗi trước đây là chỉ cộng max_tokens mà không gửi `thinking_token_budget`; hiện gửi native budget 4096/2048, tự giảm phần reasoning khi phải clamp context để chừa phần trả lời. Không tăng KV/VRAM. Giới hạn người dùng mới: 9B tối đa 30 GiB, 4B phân bổ hợp lý nhưng dưới 30 GiB; hiện KV vẫn 6/1.5 GiB, sẽ chỉ tăng 4B nếu số đo cho thấy cần.

H4 đang chạy ở `results/h200_train100_bounded_20261103`, chưa có PA cuối. Tunnel local 18000/18001 (8001 đang có tiến trình khác, không can thiệp). Chỉ dùng train; không sửa theo public. Prompt thật đã được người dùng cho phép vào RAM/GPU, thay tên nhạy cảm trước gửi; file dữ liệu/source/kết quả ở local. Bộ theo dõi VRAM ở local chỉ tính process family hai model, dừng nếu chạm 30 GiB. Receipt: `validation/h200_acceptance.json`. Sau run phải tắt/dọn service; không dừng tiến trình tenant khác.
