# NEXT_FIXES 1–3 — CPU/replay acceptance, 2026-11-04

## Kết luận

Ba sửa tổng quát sau run H200 verifier-context đã được triển khai trước public1000 Colab:

1. Sandbox compatibility modules/table globals và static code checks.
2. Trích Python an toàn từ response code; không chạy văn xuôi.
3. Debt binding dùng stable runtime reference IDs thay quote chép nguyên văn.

Verifier policy, tối đa 2 code attempts/1 verify, thinking sampling, token budget và cấu hình GPU không đổi. Không dùng H200/GPU trong đợt nghiệm thu này và không đọc gold trong replay.

## 1. Sandbox và static checks

Fresh child cài tạm `sys.modules['helpers']`, `sys.modules['tables']`, `sys.modules['tools']`; mọi object vẫn là đúng helper/DataFrame/VerifiedTools đang có. Tên bảng là Python identifier được cung cấp thêm như global nhưng không ghi đè runtime names.

Static pass trước execution hiện báo cùng lượt:

- import module không tồn tại;
- tên export sai trong helpers/tables/tools;
- global chưa định nghĩa và danh sách table globals hợp lệ;
- `return` top-level;
- keyword/số positional sai của `answer()`/`unanswerable()`;
- lỗi signature của checked tools và SyntaxError.

Replay label-free trên 99 code executions cũ: 14 bị static block, gồm 6 syntax, 4 import compat sai, 2 answer signature và 2 top-level return. **0 execution cũ từng có answer thành công bị block.**

Trong 14 execution cũ lỗi ModuleNotFoundError/ImportError/NameError: 9 đủ điều kiện chạy lại, 5 bị chặn tĩnh để model repair. Residual runtime ModuleNotFoundError/ImportError/NameError: **0**. Bốn replay tạo answer; phần còn lại có thể vẫn lỗi nghiệp vụ/type khác, không được gọi là đáp án đúng.

## 2. Code extraction

`code_response` chọn complete fenced block cuối cùng. Không có fence thì chọn suffix theo nguyên dòng dài nhất parse được; JSON unanswerable vẫn hỗ trợ. Nếu không có Python parse được, Agent ghi `Code extraction failed`, không chạy response và dùng lượt repair còn lại.

Trên 99 response code cũ: 94 parse được, 5 bị từ chối trước execution. Riêng 8 response từng dẫn tới SyntaxError: 3 giờ trích được suffix parseable, 5 bị chặn. Không đoán/sửa token bên trong program malformed.

Không đổi `presence_penalty=0.0`: NEXT_FIXES yêu cầu đo trước khi áp dụng, nhưng replay response cố định không thể đo tác dụng sampling. Thay đổi penalty ngay trước public1000 sẽ là thay đổi GPU chưa kiểm chứng.

## 3. Debt binding reference IDs

Mỗi dòng runtime rulebook/README/question được local đánh ID ổn định R###/M###/Q###. Bind prompt nhận `reference_catalog`; `params.rule` dùng R/M ID, filters dùng R/M/Q ID, evidence là danh sách ID tùy chọn hoặc null. Validator resolve ID về exact runtime text trước khi gọi checked debt tool; ID chỉ chứng minh provenance, không chứng minh chọn đúng ngữ nghĩa.

`tool=none` luôn là decline hợp lệ và bỏ qua filler fields của constrained decoder, nên hai case cũ không còn thành invalid chỉ vì field còn dữ liệu. System bind riêng không nhân đôi toàn bộ coder system/rulebook; model vẫn nhận schema, structure, probe và reference catalog.

20 synthetic shops đổi tên bảng/cột/thứ tự vẫn khớp independent Decimal oracle; invalid ID/rule/filter/reduction bị chặn. Đây là CPU contract acceptance, **không chứng minh 4B/9B sẽ tạo binding tốt hơn trên public**. Chỉ run Colab thật mới đo dispatched/declined/invalid/tool_failed.

## Kiểm chứng

- **197/197 unit tests đạt**, 24.563 giây.
- Synthetic mock100: 100 output/100 logs/0 lỗi, 19.297 giây; mock forced abstain, không đo accuracy.
- Replay: `validation/next_fixes_replay.json`; không đọc answers/evaluator.
- Test log: `validation/next_fixes_tests.log`.

## Giới hạn và bước tiếp

Không có PA mới, không có public score và không được suy diễn quality từ replay. Public1000 Colab sẽ lưu source hashes, working/final submission, per-question logs, server logs, workflow status và debug bundle. Sau run cần đếm static blocks, extraction failures, bind status, execution errors, verifier/repair và latency; chỉ leaderboard mới cung cấp score tổng.
