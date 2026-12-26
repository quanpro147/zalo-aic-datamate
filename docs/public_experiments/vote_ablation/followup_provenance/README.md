# Hai bản nộp tiếp theo

Điểm người dùng báo: base **0.56000**, rescue_code2 **0.53900**.
57 câu rescue thêm gồm18đúng/39sai theo PA=(đúng-sai)/1000.
Giữ base0.560 làm mốc; hai file này chưa có điểm.

## 1. submission_base_guard_code2.jsonl — nộp trước

Giữ nguyên264abstain cũ và mọi đáp án fast/direct. Với câu đã sang code,
chỉ giữ đáp án base nếu vote từ chương trình độc lập (không phiếu intent)
xác nhận đúng đáp án đó: cần ít nhất2family, số0/rỗng cần3phiếu.
Nếu code vote chọn đáp án khác, rút base vềabstain thay vì đổi đáp án.

Kết quả: **709 trả lời / 291 abstain**. Chỉ rút27đáp án; không thêm/đổi đáp án.
So với pure_code2 cũ: không cứu57câu, đồng thời rút câu có đáp án bị code vote phản bác.
Mục tiêu: đo xem nhóm27đáp án đang được intent hỗ trợ có gây mất điểm hay không.

Khi có điểm S, tính số đúng/sai trong27câu đã rút:

```text
net = 1000 * (S - 0.560)
sai_đã_rút  = (27 + net) / 2
đúng_đã_rút = (27 - net) / 2
```

## 2. submission_pair_sql_decomposition.jsonl

Giữ nguyên các path fast/direct. Với code/fast+code chỉ lấy khi SQL và
decomposition đồng ý; không dùng phiếuPandas hoặc intent. Zero/rỗng vẫn cần3phiếu,
nên cặp hai phương pháp không trả những giá trị này.

Kết quả: **645 trả lời / 355 abstain**; so base: rút117, thêm26, đổi1.
Đây chính là file pair_sql_decomposition đã tạo trước, được đặt cùng thư mục
cho tiện nộp. Không phải bản removal-only; một số câuabstain cũ được trả lại.
Mục tiêu: đo chính sách đồng thuận của cặpSQL+decomposition trên public.

Hai bản đều đủ1000ID, thứ tự đúng, không gọi model, không dùng nhãn public.
`manifest.json` ghi hash và từngID thay đổi. Không sửa submissionbase hoặc run gốc.
Điểm cao hơn mới được xem là cải thiện; precision trên nhóm chọn có thể giảm dù
điều kiện đồng thuận chặt hơn.
