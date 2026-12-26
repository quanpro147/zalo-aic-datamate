# Kết quả thực nghiệm

PA = (đúng − sai) / N. Bỏ qua (abstain) được 0 điểm.

- **Validation**: chấm bằng `khoa/evaluate.py` trên 631 câu của 6 doanh nghiệp tách riêng khỏi tập train.
- **Public**: điểm do cổng thi trả về cho 1.000 câu. Cổng thi không cho biết câu nào đúng hay sai. Số đúng/sai được suy ra từ
  điểm và số câu có trả lời: `đúng = (trả lời + 1000·PA) / 2`, `sai = (trả lời − 1000·PA) / 2`.

## Validation (631 câu)

| Cấu hình | Đúng | Sai | Bỏ qua | PA |
|---|---:|---:|---:|---:|
| Qwen3.5-9B gốc + agent (baseline) | 592 | 10 | 29 | 0.9223 |
| + LoRA v1 (462 mẫu) | 592 | 6 | 33 | 0.9287 |
| + LoRA v2, checkpoint 100 (3.989 mẫu) | 605 | 10 | 16 | **0.9429** |

Giới hạn khi đọc bảng này:

- Validation được dùng nhiều lần khi phát triển nên là tập hồi quy, không phải holdout sạch.
- 5 trong 16 ví dụ few-shot của bước intent (`khoa/datamate/intent_examples.py`) trùng câu hỏi validation.
- Vòng 4 đưa cả 631 câu này vào train. Vì vậy adapter cuối (c0414) **không có** điểm validation hợp lệ.
- Các adapter ở giữa (cont102, c0019, c0021) không được chấm trên validation.

## Public (1.000 câu)

| Ngày | Cấu hình | Đúng | Sai | Bỏ qua | PA |
|---|---|---:|---:|---:|---:|
| 04/11 | Phiên bản đầu, 4B duyệt code | 557 | 271 | 172 | 0.286 |
| 07/11 | 9B gốc, bỏ phiếu 3 chương trình | 648 | 88 | 264 | 0.560 |
| 10/11 | + LoRA cont102 | 704 | 95 | 201 | 0.609 |
| đến 12/11 | + LoRA c0019 | 708 | 87 | 205 | 0.621 |
| đến 14/11 | + LoRA c0021 | 707 | 78 | 215 | 0.629 |
| đến 14/11 | c0021 + verifier 4B @0.95 | 725 | 89 | 186 | 0.636 |
| 15/11 | + LoRA c0414 (vòng 4) | 724 | 87 | 189 | 0.637 |
| 15/11 | **c0414 + verifier 4B @0.95** | 740 | 98 | 162 | **0.642** |

Bản cont102 cũng đi kèm thay đổi ở đường nhanh, nên mức tăng 0.560 → 0.609 không phải do riêng LoRA.

Thứ hạng Public Leaderboard: **324**, đội FITHCMUS-6, nộp lúc 20:02 ngày 15/11/2026.

![Public leaderboard](../report/figures/public_leaderboard.png)

## Private (500 câu mỗi bộ)

| Thời điểm nộp | PA | Đúng − sai |
|---|---:|---:|
| 20/11/2026 15:33 | −0.164 | −82 |
| 28/11/2026 13:18 | **−0.026** | −13 |

![Private submissions](../report/figures/private_submissions.png)

Cả hai lần nộp đều dùng pipeline đầy đủ, 9B kèm verifier 4B. Điểm âm nghĩa là số câu sai nhiều hơn số câu đúng. Nguyên nhân khả dĩ nhất là tập private hỏi về các loại hình khác hẳn bán lẻ
(sổ chi tiêu, điểm danh lớp học, phòng trọ, cầm đồ, thẻ liệu trình). Tỉ lệ câu hỏi về doanh thu giảm từ 35,8% ở train xuống
14,8% ở bộ private đầu, nên đường nhanh ít dùng được. Phân tích đầy đủ nằm trong báo cáo.

## Ablation chính sách trên public (cùng một lượt chạy 9B gốc, 07/11)

| Chính sách | Trả lời | Đúng | Sai | PA |
|---|---:|---:|---:|---:|
| Đầy đủ | 736 | 648 | 88 | **0.560** |
| Chỉ đường nhanh | 451 | 436 | 15 | 0.421 |
| Chỉ đường code | 285 | 212 | 73 | 0.139 |
| Bắt buộc 2 chương trình đồng thuận | 709 | 625 | 84 | 0.541 |
| Bỏ điều kiện khớp intent | 793 | 666 | 127 | 0.539 |
| Chỉ SQL + decomposition | 645 | 577 | 68 | 0.509 |
| Lấy đáp án SQL khi bỏ qua | 927 | 693 | 234 | 0.459 |

Ghi chú chi tiết của từng lần nộp: [public_experiments](public_experiments/README.md).

## Ablation số phiếu (99 câu lấy từ train, chỉ đường code)

| Quy tắc | Đúng | Sai | Bỏ qua | PA |
|---|---:|---:|---:|---:|
| 3 chương trình, cần 2 phiếu | 77 | 7 | 15 | **0.7071** |
| SQL + decomposition đồng ý | 54 | 0 | 45 | 0.5455 |
| SQL + pandas đồng ý | 56 | 2 | 41 | 0.5455 |
| Pandas + decomposition đồng ý | 53 | 4 | 42 | 0.4949 |
| Cả 3 đồng ý | 43 | 1 | 55 | 0.4242 |

## Run bị loại

Run `lora_v2_a100_20261112_100730_292739` đã train trên 94 câu public nên vi phạm Rule 6 của cuộc thi. Nhóm loại run này. Không
checkpoint hay dữ liệu nào của nó nằm trong dòng adapter cuối. Dữ liệu của các vòng còn lại không trùng ID nào với public.
