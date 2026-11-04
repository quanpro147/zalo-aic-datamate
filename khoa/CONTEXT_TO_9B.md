# Cách thông tin được đưa vào 9B

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Mốc model thật hiện tại: **69/9/22, PA 0.60** trên H200; probe 34/50 completed và **0 execution gọi checked tools**. Kế hoạch P0–P4 chưa triển khai: [HANDOFF.md](HANDOFF.md), [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md). Không hiểu việc namespace/API tồn tại là model đã sử dụng nó.

## Bổ sung hiện hành: evidence cấu trúc và probe

Khi vào đường code, context thêm `MEASURED DATA STRUCTURE` (<=10.000 ký tự, ghi rõ phần lược): khóa đơn/composite đo toàn bộ dòng, giả thuyết grain, cardinality và coverage join. Toàn bộ catalog bảng/cột vẫn có. Fast path không phát sinh đo graph/probe.

9B có thêm stage **probe** không thinking, strict JSON, tối đa 512 output token / một request / 3 checks. Các phép kiểm tra describe/key/join/date_bounds/find_values chạy local qua dispatcher có whitelist, <=5 giây tổng. Report <=6.000 ký tự, được đưa vào payload `probe_observations` của cả code, repair và verify. System prompt có chữ ký `tools.merge/debt/lot_balance/count_events`; execution chứa `tool_audit` riêng.

Chi tiết, giới hạn và kiểm chứng **146 CPU tests + synthetic mock100** tại [CONTEXT_TOOLS_PROBE.md](CONTEXT_TOOLS_PROBE.md). Các đoạn mô tả cũ dưới đây cần đọc cùng bổ sung này.

Đối chiếu source ngày 2026-11-03. Đây là mô tả code hiện có, không phải một thay đổi pipeline.

## Đường truyền

Agent dựng system/user text -> LocalLLM.complete -> JSON HTTP POST /v1/chat/completions -> vLLM coder -> reasoning/content -> local parser -> sandbox hoặc intent grounding.

H200: URL local 127.0.0.1:18000/v1 qua SSH tunnel tới coder 8000 của container. Colab: coder 127.0.0.1:8000/v1. Model API kiểu Chat Completions của vLLM; không gọi dịch vụ model thương mại. LocalLLM tự tạo requests.Session trust_env=False và bearer header theo LLM_API_KEY khi có.

Payload gồm model=coder; messages có đúng hai phần system/user; seed=0, max_tokens, chat_template_kwargs.enable_thinking; stage JSON có strict response_format. Thinking dùng temperature 0.6, top_p 0.95, top_k 20 và thinking_token_budget. H200 thay tên nhạy cảm trước HTTP, alias map giữ local và khôi phục output local. File dữ liệu không upload, nhưng nội dung đã trích ra thành text có đi vào RAM/GPU remote theo sự cho phép của người dùng.

## Theo stage

| Stage | System | User text | Đầu ra |
|---|---|---|---|
| normalize | Nhiệm vụ viết lại tiếng Việt + contract | Hướng dẫn chuẩn hóa, vài ví dụ viết lại, câu hỏi gốc | JSON question; tối đa 192 token, thinking tắt |
| intent | Rulebook runtime + nhiệm vụ hiểu intent + contract | Hướng dẫn và 16 ví dụ train question/asof/intent không có đáp án, rồi compact context và question/asof | Strict intent JSON; tối đa 256, thinking tắt |
| code | Rulebook runtime + quy tắc giải + namespace thực thi + chữ ký helper + contract code | Full context, code patterns liên quan tags, nhiệm vụ viết Python, feedback | Python; 7168 token tổng, thinking cap 4096 |

Compact context chứa câu hỏi gốc, as_of_date, time_hints, view/schema/role audit tóm tắt, groups/units và các giá trị mẫu, mentions từ dữ liệu. Nó không chứa toàn bộ raw profile hay toàn bộ bảng. Intent 9B không được cho sẵn intent của parser luật; 4B mới xem hai candidate khi cần chọn.

Full context chứa question/asof, profile, mentions, classification và time_hints. Profile gồm:
- Toàn bộ tên bảng/cột và kind/dtype, số dòng mỗi bảng, tối đa 6 nguồn/table.
- Thông thường tối đa 3 dòng đầu/table.
- Mỗi cột: missing/distinct, date min/max; cột categorical có ví dụ giá trị, không mặc định có numeric quantiles/min/max.
- Status mapping ở các cột được nhận diện là trạng thái.
- README tối đa 6000 ký tự và notes/coverage notes từ loader.
- Mentions tối đa 25: exact name match, hoặc fuzzy khi không có exact, chỉ ghi giá trị đã tồn tại cùng table/column.

Trong user prompt code: context trước, rồi illustrative code patterns, task instruction, cuối cùng feedback JSON. System đưa chữ ký thực của các helper bằng inspect.signature. Không gửi toàn bộ implementation helper hoặc toàn bộ notebook/source repo.

## Nén profile hiện tại

Profiler.context giữ tên bảng/cột/type, nhưng giới hạn cell text còn 160 ký tự và categorical values còn 12 giá trị.

Nếu profile JSON >30000 ký tự: bảng không được mentions chỉ còn 1 sample row và tối đa 3 values/cột. Nếu >35000 ký tự: bỏ sample rows và values/distinct/missing, giữ schema/type/date bounds. Đây là ngưỡng ký tự, không phải token. Không có bước đảm bảo tổng prompt luôn dưới 35000 ký tự nếu schema vốn rất rộng.

Request tối đa 32768 token gồm cả input/output. Khi server trả lỗi vượt context đúng mẫu được client nhận diện, giảm output max_tokens một lần và giảm thinking tương ứng để chừa phần đáp án. Prompt quá dài vẫn có thể thất bại; hiện chưa có bộ phân bổ token chủ động cho từng phần.

## Dữ liệu đầy đủ được dùng ở đâu?

9B chỉ thấy text đã chọn. Bảng đầy đủ được loader/sandbox ở local giữ dưới dạng DataFrame. Code model trả về truy cập tables['tên bảng'], helper P.*, sql(), answer()/unanswerable(). Local thực thi code trên toàn bộ dữ liệu, không tính tổng chỉ từ các dòng sample.

Ví dụ giả: prompt có 3 dòng mẫu của orders và payments, cùng tên cột/loại dữ liệu. 9B viết groupby payment theo order rồi checked_merge. Sandbox chạy trên tất cả orders/payments. Chỉ stdout/output/error cần thiết được dùng làm feedback tiếp.

## Lượt sửa, lịch sử và trí nhớ

Mỗi lời gọi dựng lại hai messages, không gửi nguyên lịch sử hội thoại. Code lượt đầu có feedback={}. Lượt hai nhận candidate trước: code, execution answer/stdout/error và review nếu đã có. Toàn bộ reasoning trước không tự động đưa lại vào prompt.

Không có tool-discovery loop riêng. Model có thể viết code in thêm dữ liệu; nếu chưa trả answer thì stdout có thể trở thành feedback, nhưng sẽ tiêu một trong tối đa hai lượt code. Hiện không có API describe_table/find_values/check_join cho model gọi nhiều vòng trước khi viết lời giải.

Prefix cache của vLLM dùng lại token prefix phù hợp để giảm prefill; nó không fine-tune hoặc làm model nhớ dữ liệu trong weights. Gold không được inference đọc. Code đối chiếu metric hiện không được cấp trực tiếp số fast để tránh neo vào kết quả đó; feedback chỉ là các lần code trước của chính nó.

## Hạn chế liên quan chất lượng

Ngữ cảnh code vẫn giữ schema mọi bảng; phần lớn mẫu là head(3), dễ bỏ lỡ dữ liệu hiếm. Không có join graph/grain contract bắt buộc cho code. Helper signatures mô tả công cụ có sẵn nhưng chưa buộc model sử dụng đúng. Hướng đề xuất tiếp: query-focused context, probe tool có giới hạn và primitive có kiểm chứng. Xem RESEARCH_NO_FINETUNE.md; chưa triển khai các hướng này.

Source: datamate/agent.py, prompts.py, profiler.py, llm.py, sandbox.py, semantic.py và grounding.py.
