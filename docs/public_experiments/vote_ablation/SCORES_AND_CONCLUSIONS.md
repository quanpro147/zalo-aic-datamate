# Điểm public và kết luận — 07/11/2026

Điểm do người dùng báo; không có nhãn đúng/sai theo từng ID trên public.
Suy ra C/W theo PA=(C-W)/1000 và số câu đã trả lời, abstain đóng góp0.

| File | Điểm | Trả lời | Đúng suy ra | Sai suy ra | Abstain | Precision |
|---|---:|---:|---:|---:|---:|---:|
| submission_base.jsonl | **0.56000** | 736 | **648** | 88 | 264 | 88.04% |
| submission_rescue_code2.jsonl | 0.53900 | 793 | 666 | 127 | 207 | 83.98% |
| submission_base_guard_code2.jsonl | 0.54100 | 709 | 625 | 84 | 291 | 88.15% |
| submission_pair_sql_decomposition.jsonl | 0.50900 | 645 | 577 | 68 | 355 | 89.46% |
| submission_fast_direct_only.jsonl | **0.42100** | 451 | **436** | **15** | 549 | **96.67%** |
| submission_code_paths_only.jsonl | **0.13900** | 285 | **212** | **73** | 715 | **74.39%** |
| submission_abstain_sql_fallback.jsonl | 0.45900 | 927 | 693 | 234 | 73 | 74.76% |

## Kết quả mới: đóng góp theo path và SQL fallback

Hai bản tách path cộng đúng: **0.421+0.139=0.560**. Hai nhóm là phân hoạch
đáp ánbase, không đổi giá trị, nên648đúng/88sai được tách như sau:

- Fast/direct158contract +293intent: **436đúng,15sai**, precision96.67%.
  Đóng góp0.421, bằng75.18% netPA của base.
- Code161code thuần +124fast+code: **212đúng,73sai**, precision74.39%.
  Đóng góp0.139, bằng24.82% netPA của base. Chiếm **73/88=82.95%** lỗi base.
  Đây là nhóm theo path cuối; không tách riêng lỗi code thuần và fast+code, cũng
  không chứng minh cả212đáp án do chương trình thay vì metric tính ra.

Fast là nền ổn định hơn. Code vẫn bổ sung net **+0.139**, tăng421→560 điểm/1000,
không có căn cứ tắt code hoàn toàn. Điểm yếu là precision ở nhóm cầncode.
Không lấy nhómpublic này gán chung cho mọi database/private hay so ngangdev99.
Chưa phân bổ15lỗi fast riêng cho contract trực tiếp và intent vì hai nguồn vẫn gộp.

### SQL khi abstain

SQLfallback thêm191đáp án lênbase, không đổi736đáp án đã trả.
Điểm0.459−0.560=−0.101, nên191câu thêm có **45đúng,146sai**:
precision **23.56%**, net mất101điểm/1000.
Toàn file693đúng/234sai/73abstain. Việc đúng tăng648→693 không bù sai88→234.

Ở chính nhómabstain, SQL không phải fallback đáng tin. SQL mạnh nhất trong
dev99tổng thể không có nghĩa nó đúng ở nhóm các phương pháp đang bất đồng.
Chưa thay runtime hay filebase theo bảnthử nghiệm này.

## Ý nghĩa hai điểm mới

### Base guard code2

Chỉ rút27 đáp án khỏi base, không thêm/đổi câu nào. Điểm giảm0.019:
27câu rút gồm **23đúng,4sai**. Precision nhóm bị rút85.19%.
Đã cứu4lỗi nhưng làm mất23đáp án đúng. Điều kiện bắt hai chương trình xác nhận
mọi đáp án không cải thiện PA trên public này. Intent+metric có đóng góp thật
ở những câu mà code chưa đồng thuận.

### SQL + decomposition

So với base: rút117, thêm26, đổi1. Toàn file577đúng/68sai, PA0.509.
Giảm20sai nhưng mất ròng71đúng; tổng net PA giảm0.051.
Precision tăng nhẹ88.04%→89.46%, coverage giảm73.6%→64.5%, không đủ bù.
Không suy ra riêng bao nhiêu câu đúng trong nhóm117rút/26thêm/1đổi chỉ từ điểm tổng.
Không kết luận slotSQL hay decomposition yếu đi: đây là chính sách chọn trên log
cũ, không phải chạy lại hai generator.

## Kết luận chung với rescue

Rescue57câu có18đúng/39sai (precision31.58%). Vì vậy cả hai cực đều mất điểm:
nới intent gate để nhận thêm đáp án code đồng thuận thì sai tăng; siết gate để
bỏ đáp án intent hỗ trợ thì bỏ phần lớn đáp án đúng.

Base kết hợp rule/intent/metric và code đang tốt nhất trong bảy bản đã nộp.
Giữ base0.560 làm mốc, chưa đổi threshold/runtime theo các thử nghiệm này.
Không được suy luận theo ID nào đúng/sai để viết rule; chỉ có aggregate scores.

## Bước tiếp theo

Đã đo đóng góp fast/code. Giữfast/direct và chính sáchbase làm baseline.
Ưu tiên tiếp theo là chẩn đoán nhómcode/fast+code (73/88lỗi), phân biệt lỗi sinh
chương trình, lỗi hiểu nghiệp vụ, và tương tácintentvote. Nếu còn cần phân rã
điểm bằng lượt nộp, có thể táchcode thuần vớifast+code; chưa tạo thêm file.
Không tiếp tục lấySQLđơn lẻ hay nớiđồngthuận chung để lấpabstain.

Về code, ưu tiên sửa nguyên nhân sai có thể kiểm tra từ schema/rulebook: lọc
trạng thái, kỳ ngày, đủ giá vốn, tồn tại thuộc tính hỏi, grain/output. Đánh giá
trên database giữ lại thay vì tiếp tục chọn ngưỡng dựa vào public leaderboard.

## Tổ chức file

Tất cả file nộp ở thư mục `submit_public_9b_vote_ablation_v1`.
`variants_manifest.json` ghi7bản đầu; `followup_manifest.json` ghi base_guard
và SQL+decomposition; `path_variants_manifest.json` ghi3bản táchpath/SQLfallback;
`reported_scores.json` ghi7điểm người dùng báo cùng sốđúng/sai suy ra.
`followup_provenance` giữ manifest/README và bản pair trùng
từ thư mục cũ, nội dung submission không thay đổi khi chuyển.
