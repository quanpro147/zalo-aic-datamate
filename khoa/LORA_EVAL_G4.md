# Đánh giá adapter pilot trên G4 96 GB

Gói upload: `khoa/drive_upload_lora_eval_g4_v1/khoa`, khoảng1MiB, không ZIP, không model/database/dataset train. Copy/merge nội dung vào `MyDrive/ZAIC/khoa`. Mở `colab_lora_eval_g4.ipynb` bằng **runtime G4 96GB mới**, Run all. Notebook này chưa dành cho A10080 vì dùng profile `g4_coder` đã đối chứng.

Giữ sẵn trên Drive:

- `MyDrive/ZAIC_assets`: environment và base9B của lần inference trước.
- `MyDrive/ZAIC/data_raw/train/data`: database validation.
- `MyDrive/ZAIC/khoa/results/lora_a100_20261108_023203_335385`: **run train thật**, gồm `train_status.json`, `train_config.json`, `adapter_final/adapter_config.json`, `adapter_final/*.safetensors` và tokenizer. Folder notebook `khoa/results/lora_a100` tải về repo không chứa adapter.

Nếu tên run khác, sửa `TRAIN_RUN_NAME` trong cell đầu. Lần đầu để `RESUME_RUN_NAME=''`. Không upload462record hoặc base model lần nữa.

## Những gì notebook thực hiện

1. Restore venv vLLM0.33 và base9B; xác nhận revision bằng trainconfig.
2. Tạo venv PEFT riêng, dùng BF16 để `merge_and_unload(safe_merge=True)` trên GPU. Merged model lưu tại `/content/zaic_merged_pilot`, không copy18GB weights lên Drive. Process merge thoát trước khi khởi động vLLM. Lưu hash adapter và merged weights trong `merge_receipt.json`.
3. Stage6business validation lên SSD, precache một lần.
4. Start một server9B merged, không có4B. Warmup rồi **smoke20 câu từng có code candidates trong baseline**, chọn theo ID và độ phủ business, không chọn theo đúng/sai. Giữ3slot, tối đa2repair/slot, thinking, vote và timeout như baseline.
5. Khi smoke hoàn tất không có question/infrastructure errors, chạy **631 câu full flow**, bao gồm460residual và171direct. Smoke20 được chạy riêng rồi chạy lại trong631; không trộn kết quả hai lần. Semantic abstain/sai của smoke vẫn được giữ để phân tích; không dùng gold để quyết định có chạy full hay không.
6. Tắt server rồi mới mở gold để phân tích paired, per-family, candidate oracle và nhóm ID cố định. FlushDrive và trảGPU cả khi phase chính thất bại.

**Phạm vi adapter:** bản merge áp dụng cho **mọi stage coder**, kể cả intent/normalize. Không gọi đây là thử nghiệm chỉ đổi code generator. Full631 kiểm luôn direct và router; báo cáo tách nhóm code139 cố định theo baseline, không đổi mẫu số khi routing đổi. Muốn giữ base cho intent cần một thí nghiệm serving riêng; gói này chưa thực hiện điều đó. Chính sách thinking khi inference giữ nguyên dù target SFT là non-thinking completion.

Baseline: run `pilot760_g4_9b_20261107_165207_203906`. Builder kiểm hash toàn bộ `datamate/*.py` và `run.py` khớp snapshot này; không đổi prompt/helper/vote trong thí nghiệm. Full631baseline được ghép460prediction đã chạy với171direct đã kiểm. Không dùng nhãn baseline để chọn smoke.

## Đọc kết quả

`khoa/results/lora_eval_g4_<timestamp>/analysis/lora_eval_report.json` có:

- `groups.full631`, `residual460`, `direct171`, `baseline_code139`: baseline/adapter PA, số đúng/sai/abstain và transitions trên cùng ID.
- `paired.changed`: đáp án trước/sau và delta điểm. Đúng→sai mất2điểm; abstain→đúng được1điểm.
- `business_cluster_bootstrap_95_percentile`: bootstrap theo6business; chỉ mô tả độ bất định, ít business chưa chứng minh tổng quát.
- `current_routes_and_candidates`: route/family và oracle của lượt mới; `fixed_code139_candidate_oracle` giữ mẫu số139 dù routing đổi.
- `smoke`: độ chính xác smoke chỉ chấm sau inference, không dùng làm gate chọn cấu hình.

Baseline residual460:421đúng/10sai/29abstain,PA0.893478. Full631:592/10/29,PA0.922345. Code139:100/10/29,PA0.647482. Không train tiếp hoặc nộp public trước khi biết adapter có hồi quy không. Ngưỡng thử nghiệm mong muốn: code139PA tăng khoảng0.02 và full631không giảm; đây là tiêu chí vận hành, không phải kết luận thống kê.

Resume: điền tên `lora_eval_g4_...` vào `RESUME_RUN_NAME`, chạy runtime mới. Adapter/config/source/split phải khớp; partial results được giữ. Merge phải tạo lại nếu SSD đã mất. Không tự tái dùng phase đã ghi budget-exhausted placeholders hoặc question errors: sửa nguyên nhân và tạo run mới. Nếu merge bị ngắt giữa chừng trên cùng runtime, dùng runtime mới để bỏ folderSSD chưa hoàn tất; không xóa adapter trênDrive.

Trần inference mặc định4giờ, kết thúc sớm khi xong. Chưa benchmark adapter GPU; thời gian không được đảm bảo. Merged artifact/API đã kiểm logicCPU, vẫn cần smoke thật trên vLLM để xác nhận tương thíchQwen3.5.

Tham khảo API chính thức: [PEFT checkpoint và merge](https://huggingface.co/docs/peft/developer_guides/checkpoint).
