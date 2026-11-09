# Đánh giá adapter trên A100 40 GB

Copy/merge nội dung `khoa/drive_upload_lora_eval_a10040_v1/khoa` vào `MyDrive/ZAIC/khoa`. Gói khoảng1MiB, khôngZIP, khôngweights/database/datasettrain. Mở **colab_lora_eval_a10040.ipynb**, chọn **A10040**, dùng runtime mới và Run all. Không mở notebookG4 cũ.

Cellđầu có `TRAIN_RUN_NAME='lora_a100_20261108_023203_335385'`, trỏ vào runtrain thực tế trênDrive. Cần giữ `khoa/results/<TRAIN_RUN_NAME>/train_config.json`, `train_status.json` và đầy đủ `adapter_final` (weights/config/tokenizer). Không cần upload lại dataset462record hoặc tảiadapter vềmáy rồi uploadngược.

Cần assets ở `MyDrive/ZAIC_assets` và database ở `MyDrive/ZAIC/data_raw/train/data` hoặc `data_raw/train/train/data`.

## Cấu hình dành riêng một 9B, không4B

| Thành phần | Cấu hình |
|---|---|
| Merge và inference | BF16; không lượng tử hóa |
| KV coder | 10GiB thay vì64GiB ởG4 |
| Model/process memory limit | 34GiB; runtime reserve4GiB |
| Memory fraction | tối đa0.86, giới hạn theo freeVRAM/pool |
| Worker / request đồng thời | 4 / 4 |
| Server max sequences | 6 |
| Prefill | 2048token |
| Context | 32768token, giữ nguyên |
| Smoke | 20câu có code trongbaseline |
| Validation | 631câu =460residual +171direct |
| Code | 3slot, sửa tối đa2lần/slot, khôngđổi prompt/vote/thinking |
| Deadline mỗi câu / repair | 360giây /90giây, giữ nguyênbaseline |
| Trần inference toànlượt | 21600giây (6giờ), kết thúc sớm khi xong |

Đây là override chỉ dành eval, không sửa profileA10040 hai model của pipeline cũ. Staticfit ước tính ~30.5GiB, server còn đo footprint và warmup thật. Chưa benchmark GPU; không hứa thời gian hoàn tất hoặc so sánh hoàn toàn không chịu ảnh hưởng latency. Báo cáo vẫn cần xem timeout/abstain vì A100 khácGPUbaselineG4 và concurrency thấp hơn.

Mergeadapter thực hiện trênGPUtrong process riêng và ghi checkpointBF16 xuốngSSD `/content/zaic_merged_pilot` (~18GiB). Process merge thoát trước khi startvLLM để giải phóngVRAM. Không chạy train vàeval cùngruntime, không khởi động lại model4B. Không cần cài `causal-conv1d`/FLA cho bước evalvLLM này; các gói đó dành train.

Scope: adaptermerge áp dụng cảintent/normalize. Vì thế chạy lại đủ631, không chỉ ghép171direct mà bỏkiểm. Gold chỉ đọc sau inference; reporttáchfull631,460residual,171direct,139codeIDcốđịnh. Nguồn inference/datamate có hash khớp baselinepilot760. Sốslot/repair/vote/prompt/seed giữ nguyên; requestconcurrency vàKV thayđổi theo GPU.

Kết quả: `khoa/results/lora_eval_a10040_<timestamp>/analysis/lora_eval_report.json`. Có PA, đúng/sai/abstain, transitions từngID, family/candidateoracle, bootstrap theo6business. Baseline full631PA0.922345; residual460PA0.893478; code139PA0.647482. Không quyết định train thêm chỉ dựa trên loss.

Resume: điền đúng tên `lora_eval_a10040_...` vào `RESUME_RUN_NAME`, Runall trên runtimeA100 mới. Không resume runG4 vì profile/config khác. Dữ liệu đã hoàn tất được giữ; merge tạo lại nếuSSD mất. Nếu có phase ghi error hoặc hếtbudget thì xemlog và tạo runmới sau khi xửlý, không coi abstain doinfra là chất lượngmodel. Notebook flushDrive vàtrảGPU trongfinally của bước chính.
