# Public1000 — general contracts v3

Điểm public: **0.455**, theo người dùng báo ngày 07/11/2026; tăng **0.081** so với 0.374.

**Nộp `submission.jsonl` trong thư mục này.** File đã chuẩn hóa UTF-8 không BOM,
đúng 1000 dòng/ID/thứ tự câu hỏi, không thiếu/thừa ID, không lỗi runtime.

- 495 câu có đáp án, 505 abstain.
- 158 đáp án từ contract mới; 337 từ phép tính fast hiện tại với đồng thuận giữa
  parser và intent đã lưu trong run public cũ. Không tái sử dụng đáp án code cũ.
- So với bản đã được người dùng báo **0.374**: giữ nguyên 393 đáp án, thêm 99,
  đổi 3, rút 6 về abstain vì quantity/unit không qua semantic audit đầy đủ.
- Không đọc gold, không chạy lại LLM/GPU. Đây là CPU replay, không phải benchmark model mới.

SHA256: `00ce1caa6fa9ac2d348f647ad98ac4f1df2b775fea79aff1513c16eab7c41f4b`.

`audit.json` ghi provenance từng câu và hash runtime; `submission_manifest.json`
ghi kiểm tra file; `comparison_to_0374.json` ghi các ID thay đổi.

Lệnh tái lập (dùng out_dir mới để không ghi đè):

```powershell
python khoa/tools/replay_public_fast_current.py --split_dir data_raw/public_test --data_dir data_raw/public_test/data --old_run khoa/results/public1000_g4_20261105_103654_087587 --out_dir submit_public_v9/diagnostic_general_contracts_v3_public1000 --contracts
```
