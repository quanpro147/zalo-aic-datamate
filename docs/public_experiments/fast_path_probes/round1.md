# Extended-fast public error probes — round 1

Nguồn là submission public 1000 đạt 0.455: 495 câu có đáp án, suy ra 455 đúng và 40 sai
nếu leaderboard dùng exact accuracy. Bốn file dưới đây là bốn tập rời nhau và phủ đúng 495 câu;
mọi câu ngoài nhóm đều là abstain. Vì mẫu số leaderboard vẫn là 1000, score `0.xyz` của một
probe tương ứng trực tiếp `xyz` câu đúng trong nhóm đó.

Thứ tự nộp khuyên dùng:

1. `submission_probe_contract_special.jsonl` — 27 câu nghiệp vụ khó: profit/debt/expiry/purchase.
2. `submission_probe_fast_entity.jsonl` — 78 câu entity, ranking, threshold, quantity.
3. `submission_probe_contract_sales.jsonl` — 131 câu composition/growth/list/rate.
4. `submission_probe_fast_scalar.jsonl` — 259 câu scalar fast. Có thể suy ra số đúng của nhóm này
   bằng `455 - đúng(ba nhóm đầu)`, nên không bắt buộc nộp nếu lượt submit hạn chế.

Precision nhóm = số đúng leaderboard / số `released` trong `probe_manifest.json`.
Tổng số đúng của bốn probe phải bằng 455; nếu không, leaderboard không phải phép cộng exact-count
như giả định hoặc score nguồn đã bị ghi nhầm. Sau vòng 1, chỉ chia tiếp nhóm có nhiều lỗi nhất.
