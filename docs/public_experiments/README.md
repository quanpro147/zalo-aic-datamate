# Các lần nộp thử trên Public Leaderboard

Ghi chú và điểm của những lần nộp dùng để so sánh chính sách. Đây là nguồn của bảng ablation trong [RESULTS.md](../RESULTS.md).

| Thư mục | Nội dung |
|---|---|
| [vote_ablation](vote_ablation/SCORES_AND_CONCLUSIONS.md) | Các chính sách bỏ phiếu và bỏ qua, chạy trên 9B gốc (07/11/2026) |
| [v9_diagnostics](v9_diagnostics) | Điểm của các bản chẩn đoán trước khi dùng bỏ phiếu |
| [fast_path_probes](fast_path_probes) | Ba vòng dò lỗi của đường nhanh |

- Các file dự đoán (`*.jsonl`) và manifest chứa ID câu hỏi không có trong repo vì liên quan tới dữ liệu cuộc thi.
- Điểm do nhóm ghi lại từ cổng thi. Số đúng/sai được suy ra từ điểm tổng, không có nhãn từng câu.
- Trước đây các thư mục này nằm ở gốc repo với tên `submit_public_*`. Ghi chú cũ và một số script phân tích trong
  `khoa/tools/` vẫn dùng tên đó. Các script ấy cần file dự đoán nên không chạy được từ bản clone mới.
