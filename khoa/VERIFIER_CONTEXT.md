# Thử nghiệm prompt/context riêng cho verifier 4B

Ngày theo client: 2026-11-04. Người dùng chốt sửa prompt/context rồi chạy lại cùng 100 mẫu H200. Thử nghiệm này giữ model, GPU, sampling, budgets và **policy sau verdict**; không triển khai toàn bộ checklist V1, policy V2 hoặc fine-tune.

## Thay đổi source

`datamate/verifier_context.py` chứa system/task riêng cho 4B, phân tích AST truy cập dữ liệu, evidence CPU, helper tracing và packet builder. `agent.py` chỉ dùng nhánh riêng khi stage=verify; các stage coder/bind/intent không dùng system prompt này. `sandbox.py` bổ sung evidence trước execution và trace helper trong fresh process.

System mới không chứa hướng dẫn viết Python, gọi answer(), các ví dụ sinh code hoặc toàn bộ chữ ký API không liên quan. Nhiệm vụ là kiểm một candidate đã thực thi, chỉ báo lỗi có căn cứ, không tự thêm điều kiện, audit rỗng không phải sai, audit passed không chứng minh mọi ngữ nghĩa đều đúng. Issues có thể tham chiếu line/rule/evidence IDs nhưng đây là hướng dẫn trong schema cũ, chưa có local validator kết luận đúng/sai từ reference.

Packet verify gồm:

- Câu hỏi gốc/as_of/time_hints; output hint ghi rõ chỉ là gợi ý parser, không thay yêu cầu gốc.
- Rulebook runtime chia đoạn có ID. Giữ preamble, luật chung, các đoạn không nhận diện và các dependency được tham chiếu. Chỉ bỏ block nghiệp vụ nhận diện được là không liên quan; không cắt code/luật chỉ để đạt giới hạn token tùy ý.
- README runtime, catalog toàn bộ tên bảng/cột (để thấy dependency code có thể bỏ sót), schema/type/rows tập trung trên bảng code truy cập.
- Chữ ký/docstring của helpers được dùng; hành vi helper phải được đối chiếu với luật chứ không được coi là chân lý chỉ vì tên hàm.
- Toàn bộ code đánh số L1..., execution answer/stdout/tool_audit, independent evidence, helper trace, probe observations.

Không đưa gold, verdict cũ hay reasoning của 9B vào packet. Stdout/comment do code viết được đánh dấu là dữ liệu cần kiểm; không xem một số được in ra là bằng chứng độc lập.

## Evidence CPU thực sự được đo

Đo từ bảng runtime **trước khi generated code sửa dữ liệu** trong child process. Không thực thi model code để suy ra provenance. AST có thể giải được aliases/subscript/loc/helper arguments/literal SQL table names và structured debt dispatch; dynamic access không giải được ghi rõ, không đoán tên bảng.

Các số đo gồm số dòng, khoảng ngày quan sát, null, distinct/duplicate của key đơn/composite; tính thêm trên các khoảng ngày concrete có sẵn trong time_hints. Khoảng ngày dùng so sánh ngày normalize để gồm hết ngày cuối. Key/grain chỉ là candidate cấu trúc; distinct groups không tự chứng minh số đơn/số đợt mà câu hỏi muốn.

Giới hạn: tối đa 6 bảng, 4 cột có dạng mã/ID/round và 4 cặp khóa mỗi bảng; tối đa 2 date columns và 2 time-hint intervals, giữ tối đa 3 scopes. Tối đa 24 facts và 6000 ký tự phần facts. Bảng trên 500000 dòng bỏ thống kê full-row, ghi skipped, **không sample rồi tuyên bố là thống kê đầy đủ**. Budget thống kê 2 giây được kiểm giữa các phép tính, không phải hard timeout riêng; toàn bộ child vẫn bị kill theo deadline sandbox <=20 giây.

Helper tracing tối đa 8 call thành công của valid_orders/order_flags/count_orders/debt_by_order/checked_merge trong namespace: input/output rows, return/cancel IDs có được truyền hay không, trạng thái trước/sau khi đủ dữ liệu. Wrapper trả nguyên kết quả gốc, không sửa thuật toán/filter. Code import hàm trực tiếp hoặc gọi helper nội bộ có thể không được wrapper thấy; trace rỗng không chứng minh hàm không chạy hoặc code sai. Tool audit vẫn tách riêng và mọi failed contract vẫn chặn answer như cũ.

Evidence không đo được có trạng thái unavailable/skipped; không được biến thiếu evidence thành bằng chứng số 0 hoặc lỗi candidate.

## Những thứ giữ nguyên

- Response schema **verdict ok/fix, issues <=2×200 ký tự, confidence 0..1**; không yêu cầu 7 đoạn giải thích trong 384 output tokens.
- Thinking 4B cap2048 + base384; coder/bind3072+4096, sampling precise-coding hiện hành. Không đổi KV/context/prefill/worker hay thêm model request.
- Tối đa 2 lượt sinh và 1 verify trong300 giây. ok+confidence>0.5 nhận candidate; fix cho repair và repair sau verify vẫn có thể được nhận không verify lại. Rủi ro này **chưa được sửa**.
- Đã so AST hàm `_review` và phần quyết định accept/repair của `_code_path` với source baseline trong debug_bundle: không đổi. File prompts.py của coder không đổi.
- `verifier_request` lưu đúng system/prompt ở log verify local để replay sau này có request đã capture; không chứa bearer key và không upload file log/bundle lên remote.

## Kiểm chứng trước GPU

- **186/186 tests CPU**, **25.752 giây**, gồm8 test mới ở `tests/test_verifier_context.py`.
- Kiểm alias/loc/literal SQL/dynamic access; composite groups theo kỳ kể cả giờ cuối ngày; output bound/huge table skipped; helper trace không đổi kết quả; đo trước mutation trong child thật; giữ toàn code/exception/dependency; Agent dùng system riêng và vẫn chỉ một verify.
- CLI synthetic mock100: **100 rows/100 logs/0 lỗi**,100 dedicated verify request được capture; **22.015 giây**, source hash không đổi. Mock luôn abstain, không phải accuracy.
- Layout CPU trên cùng48 candidate của run trước, không gọi model/gold: median **43956.5 →26338.5 ký tự**, median tỷ lệ giảm **38.96%**, max packet mới40008 ký tự. **Ký tự không phải token**; không khẳng định đạt4–6k token, không cắt mất code/luật để đạt mục tiêu đó. Token thực phải đo từ H200.
- GPU config6 file so hash không đổi. Logs/receipts: `validation/verifier_context_*`.

## Đánh giá và nguồn tham khảo

Run H200 `results/h200_verifier_context100_20261104/` đã hoàn tất: **75 đúng / 3 sai / 22 abstain, PA 0.72**, 0 lỗi runner/infrastructure; inference **1059.422 giây**, workflow **1309.078 giây**, peak 9B/4B **29.1426/17.3438 GiB**, cleanup đạt. Mốc trước là 77/7/16, PA0.70.

Trên đúng candidate execution trước verify, 4B có `ok` **8 đúng/2 sai** và `fix` **18 đúng/12 sai**: `ok` precision 80%, false-fix trên candidate đúng **69.231%**, fix recall trên candidate sai **85.714%**. So mốc trước, recall lỗi tăng nhẹ nhưng precision giảm và false-fix tăng mạnh; giả thuyết verifier phân biệt tốt hơn **không đạt**. Prompt token median **8173.5**, p95 **11160.85**, max **12138**, nên mục tiêu mềm 4–6k token cũng chưa đạt. Chi tiết: [analysis](analysis/h200_verifier_context100_20261104.md), [receipt](validation/h200_verifier_context100_acceptance.json).

Full100 khác source và candidate sampling nên không phải ablation có kiểm soát của riêng4B. Bộ fixed82 candidate/54 câu đã xem vẫn là development data; nếu replay prompt mới thì giữ candidate/context/baseline cố định và chặn labels khỏi request. Có synthetic evidence không đồng nghĩa đã có holdout ngành/doanh nghiệp sạch.

Thiết kế tham khảo, không coi kết quả nghiên cứu là bảo đảm Qwen4B sẽ cải thiện:

- [Lost in the Middle, TACL2024](https://aclanthology.org/2024.tacl-1.9/): rủi ro truy xuất thông tin liên quan trong context dài.
- [CRITIC, ICLR2024](https://proceedings.iclr.cc/paper_files/paper/2024/hash/fef126561bbf9d4467dbb8d27334b8fe-Abstract-Conference.html): critique dựa phản hồi công cụ.
- [LLMs cannot find reasoning errors, ACL2024](https://aclanthology.org/2024.findings-acl.826/): tách khả năng tìm vị trí lỗi và sửa lỗi đã biết.
- [Qwen3.5-4B model card](https://huggingface.co/Qwen/Qwen3.5-4B): preset precise coding phù hợp sampling đang giữ.
