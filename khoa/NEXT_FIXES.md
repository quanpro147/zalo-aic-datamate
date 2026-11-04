# Việc cần sửa tiếp — rút từ run `h200_verifier_context100_20261104`

> **Cập nhật triển khai 2026-11-04:** mục **1–3 đã xong ở mức CPU/replay**, 197/197 tests và synthetic mock100 0 lỗi. Replay 99 code executions: 14 static block, **0 block trên execution cũ từng có answer**; 14 lỗi namespace còn 0 runtime import/name residual. Trong 8 SyntaxError cũ, 3 response giờ parse được và 5 bị chặn. Debt ID đạt 20 synthetic shops nhưng chưa có model thật. Mục 4 giữ nguyên; mục 5 chưa đo. Chi tiết: [analysis](analysis/next_fixes_cpu_20261104.md), [receipt](validation/next_fixes_acceptance.json).

> **Cho Codex:** H200 đã bị thu hồi (2026-11-04), không có GPU. Làm mục 1–3 và kiểm bằng CPU: unit test mới cho từng mục + toàn bộ `python -m unittest discover -s tests` + mock100 0 lỗi. Có thể **replay offline** trên log có sẵn ở `results/h200_verifier_context100_20261104/logs/` (code đã sinh, response bind/code, không cần model): (1) chạy lại code của các execution lỗi qua sandbox mới, đếm số lỗi import/NameError còn lại; (2) chạy `code_response` mới trên 99 response code, đếm số lần trả văn xuôi; (3) chạy validator binder mới trên 6 plan cũ không giải quyết được vì plan cũ trích văn bản, nên cần test synthetic cho ID. Chỉ đọc gold khi chấm, không đưa ID/đáp án từ log vào inference. Báo cáo số trước/sau. Không đổi chính sách verify (mục 4), GPU config hay số lượt code. Mục 5 và mọi số PA mới cần GPU — để lại.

Run: 75 đúng / 3 sai / 22 abstain, PA 0.72. Fast path 54/54 đúng; **toàn bộ điểm mất nằm ở code path (46 câu: 21/3/22)**. 15/22 abstain là do cả hai lượt code crash (chưa tới verify), 7/22 là verify `fix` rồi repair không ra đáp án. Mọi sửa dưới đây là tổng quát, không theo ID câu/doanh nghiệp.

## 1. Shim môi trường sandbox (≈13/41 lỗi execution) — **đã triển khai CPU/replay**

Model hiểu sai namespace của sandbox:

| Lỗi | Số lần |
|---|---:|
| `import helpers` / `from helpers import …` (helper đã là global) | 5 |
| `from tables import X` (Python import nhầm PyTables của Anaconda) | 3 |
| `from tools import …` | 2 |
| Dùng tên bảng như biến (`don_hang`) → NameError | 2 |
| `answer(answer=…)`, `return` ngoài hàm | 2 |

Sửa ở [datamate/sandbox.py](datamate/sandbox.py) `_execute`:
- Trong process con, đăng ký `sys.modules['helpers']`, `sys.modules['tables']` (thuộc tính = DataFrame), `sys.modules['tools']` trỏ về đúng đối tượng của namespace.
- Gán mỗi tên bảng là identifier hợp lệ thành biến global (không ghi đè tên đã có).
- Mở rộng kiểm tĩnh AST (cùng chỗ `static_tool_errors`): import module không tồn tại, tên chưa định nghĩa, `return` top-level, keyword sai của `answer()` → không chạy, gửi danh sách tên hợp lệ cho lượt sửa.

## 2. Trích code khi thinking cạn budget (≈6 SyntaxError) — **đã triển khai extractor; penalty chưa đổi**

- 31/99 lượt code dùng hết 4096 token thinking (lặp "Wait, I need to check… I will check both"); 4 lượt cắt ở 7168.
- Khi đó content bắt đầu bằng văn xuôi; [datamate/llm.py:55](datamate/llm.py#L55) `code_response` không có fenced block nên trả nguyên đoạn văn → chạy văn xuôi như code → SyntaxError dòng 1.

Sửa:
- Lấy fenced block **cuối cùng**; nếu không có thì lấy hậu tố dài nhất `ast.parse` được; nếu không parse được thì không chạy, feedback "chỉ trả code Python".
- Thử `presence_penalty` 1.0–1.5 (hiện 0.0) trong `THINKING_SAMPLING` — đo bằng replay trước khi áp dụng.

## 3. Debt binder: trích dẫn bằng ID (6/6 câu debt invalid, 0 dispatch — hai run liên tiếp) — **đã triển khai CPU; chờ model thật**

- Binder đòi ~8 đoạn trích nguyên văn (rule, 5 evidence, mỗi filter); một đoạn sai là hỏng cả binding.
- [datamate/tool_specs.py:104-107](datamate/tool_specs.py#L104-L107) và `debt_binding._reference` so với **markdown thô**: README `- **Phải thu**: tổng tiền đơn`, model viết `Phải thu: tổng tiền đơn` → bị loại.
- Đo lại trên log: 11/50 trích dẫn qua được; bỏ markdown → 25/50; **vẫn 0/6 plan qua hết** vì model còn diễn đạt lại ("§4:", "Luật 4:", nối tiêu đề cột bảng + ô bằng ":").
- 2 câu trả `tool: none` nhưng điền filters → bị coi là invalid thay vì declined.
- Hệ quả: binding đốt lượt 1, câu debt chỉ còn 1 lượt code và không được verify.

Sửa:
- Đánh số từng câu / dòng bảng của RULEBOOK và README (`R12`, `M7`…), đưa vào prompt bind; model chỉ trích **ID**; validator kiểm ID tồn tại.
- Bỏ bắt buộc trích dẫn cho các trường `evidence` (không chỗ nào dùng ngữ nghĩa của chúng) hoặc chuyển thành ID tuỳ chọn.
- `tool: none` → declined, bỏ qua các trường khác.
- Cân nhắc: binding thất bại không nên tiêu lượt code thứ nhất (hoặc lượt code còn lại vẫn được verify).

## 4. Verifier: giữ chính sách hiện tại

Báo cáo run nói 4B thiên về `fix` (false-fix 69% trên candidate đúng) — đúng ở mức candidate, nhưng tính trên **điểm cuối** của 31 câu code path có verify:

| Chính sách | Đúng / Sai / Abstain | Net |
|---|---|---:|
| Hiện tại (verify → repair) | 21 / 3 / 7 | **+18** |
| Bỏ verifier | 20 / 11 / 0 | +9 |
| `fix` → abstain | 8 / 1 / 22 | +7 |

→ Không chuyển sang "fix thì abstain". Việc cần giảm: 6 câu đúng mất đáp án sau repair, 1 câu thành sai.

## 5. Tính tất định

20 câu đổi kết quả giữa hai run liên tiếp (khác source). Luật cho lệch PA ≤ 0.03. Cần chạy **cùng source hai lần** trên 100 câu để tách nhiễu sampling trước khi đóng băng Docker.

## Ghi chú khác

- Thời gian/câu: median 48 s, p95 165 s, max 189 s (giới hạn 300 s).
- Rulebook public (23.8k ký tự) khác rulebook train (18.8k) — code phải dựa rulebook runtime, không hard-code theo bản train.
