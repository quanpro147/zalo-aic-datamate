# H200 verifier-context regression — 2026-11-04

## Kết luận

Run `results/h200_verifier_context100_20261104/` hoàn tất đủ 100 câu, không có lỗi runner hoặc infrastructure: **75 đúng / 3 sai / 22 abstain, PA 0.72**. Mốc ngay trước trên cùng bộ câu là 77/7/16, PA 0.70. Sai giảm 7 xuống 3 nhưng abstain tăng 16 lên 22; đây là đổi trade-off an toàn, không phải bằng chứng verifier 4B phân biệt đúng/sai tốt hơn toàn diện.

Inference mất **1059.422 giây**; toàn workflow gồm warmup, đánh giá, xuất bundle và cleanup mất **1309.078 giây**. Peak VRAM 9B/4B là **29.142578125 / 17.34375 GiB**, dưới trần 30 GiB mỗi model. Coder và verifier đã dừng, khóa phiên đã xóa. Không có file source nào trong snapshot đổi trong lúc chạy.

## So sánh pipeline

| Chỉ số | Mốc `h200_debt_binding100_20261103` | Run này |
|---|---:|---:|
| Đúng / sai / abstain | 77 / 7 / 16 | **75 / 3 / 22** |
| PA | 0.70 | **0.72** |
| Inference | 800.469 s | **1059.422 s** |
| Verify calls | 48 | **40** |
| Lỗi runner/infrastructure | 0 / 0 | **0 / 0** |
| Peak 9B / 4B | 29.1426 / 17.3281 GiB | **29.1426 / 17.3438 GiB** |

Hai run dùng cùng hash 100 câu nhưng candidate được model sinh lại và H200 là máy dùng chung. Vì vậy chênh lệch score/thời gian không phải ablation cô lập của prompt 4B và không được quy nhân quả cho một thay đổi.

Outcome transition: 68 correct→correct, 10 abstain→abstain, 5 abstain→correct, 1 abstain→wrong, 3 wrong→abstain, 9 correct→abstain, 2 wrong→correct và 2 wrong→wrong.

## Đo trực tiếp verifier 4B

Chấm candidate execution ngay trước verify bằng gold offline, không dùng final outcome đã qua repair/fast override:

| Quyết định 4B | Candidate đúng | Candidate sai |
|---|---:|---:|
| `ok` | 8 | 2 |
| `fix` | 18 | 12 |

- `ok` precision: **80.0%** (mốc trước 85%).
- False-fix trên candidate đúng: **18/26 = 69.231%** (mốc trước 15/32 = 46.875%).
- Fix recall trên candidate sai: **12/14 = 85.714%** (mốc trước 13/16 = 81.25%).
- Cả 40 response verify đều `finish_reason=stop`; không response bị cắt.
- Prompt tokens: min **6641**, median **8173.5**, p95 **11160.85**, max **12138**. Mục tiêu mềm 4–6k token chưa đạt.
- Verify latency: median **23.391 s**, p95 **24.696 s**, tổng **936.998 s** tính cộng theo request song song.
- Cả 40 candidate có independent facts, median/max đều 8 facts; chỉ 2 candidate có helper trace vì code chủ yếu dùng pandas trực tiếp.

Trong 30 candidate bị `fix`, repair cho kết quả:

- Candidate sai: 4 correct, 4 wrong, 4 không có answer.
- Candidate đúng: 11 vẫn correct, 1 thành wrong, 6 không có answer.

Context CPU có ích để bắt một số lỗi grain và recall lỗi tăng nhẹ, nhưng prompt/quyết định hiện hành **quá thiên về `fix`**. Policy nhận repair mà không verify lần hai tiếp tục là rủi ro: một candidate đúng bị sửa thành sai và sáu candidate đúng mất answer.

## Theo nhóm và lỗi còn lại

- Delivery: **3 đúng / 0 sai / 1 abstain**, tốt hơn mốc trước có 3 sai. Đây là tín hiệu phù hợp với evidence khóa/grain, nhưng chưa phải causal proof do candidate được sinh lại.
- Debt: 6 abstain; binder có 6 response invalid, 0 dispatch. Thay đổi verifier không chữa debt.
- Inventory: 2 đúng / 1 sai / 4 abstain.
- Slow mover: 1 đúng / 2 sai / 2 abstain; PA -0.2.
- Ba final wrong gồm 1 inventory và 2 slow-mover. Không thêm luật theo ID/doanh nghiệp từ các lỗi này.

Probe hoàn tất 54, unavailable 2, không dùng 44; 143/146 checks hoàn tất. Có một tên bảng/cột không hợp lệ và một plan bị cắt. Không execution nào dùng checked tools. Code có 99 calls, bind 6 calls, verify 40 calls.

## Nghiệm thu và hướng tiếp

Thay đổi đạt yêu cầu kỹ thuật: dedicated verify request được capture local, independent evidence được đo trước mutation, 186/186 CPU tests và synthetic mock100 0 lỗi, full100 không lỗi, source đóng băng và cleanup đạt. Nhưng giả thuyết “prompt/context mới làm 4B chính xác hơn” **không đạt** theo false-fix và `ok` precision.

Hướng tiếp theo nên là replay có kiểm soát trên candidate cố định (request không chứa label), đo threshold/prompt wording mà không sinh lại candidate. Trọng tâm trước mắt là giảm false-fix bằng cách bắt 4B phân biệt “evidence chứng minh sai” với “evidence chưa đủ”, rồi mới cân nhắc thay policy repair. Không thêm condition theo ba câu sai hiện tại và không fine-tune trong bước này.

Gold chỉ được đọc sau inference để đánh giá. Bộ 100 đã dùng nhiều lần để phát triển nên là regression/dev set, không phải holdout độc lập.
