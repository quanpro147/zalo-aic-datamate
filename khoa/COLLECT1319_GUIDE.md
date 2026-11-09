# Thu dữ liệu 1.319 câu, lọc và train tiếp

Đây là pipeline chuẩn bị dữ liệu train. Chưa chạy inference hay train GPU trong workspace: máy local hiện chỉ có GPU 4 GB. Gói upload không có model, bảng dữ liệu hoặc ZIP.

## Cần làm gì và vì sao

Train partition có 1.815 câu; 496 câu từng được extended fast trả trực tiếp, còn **1.319 câu residual**. Trong số đó 300 câu đã có log ba nhánh code từ model base. Lượt mới dùng adapter v1:

- Thu tín hiệu intent/fast cho **1.319 câu**. Flow intent-only ghi rule intent, intent 9B và lỗi validation khi có; **không sinh code, không tính đáp án cuối**. Nếu fast không hỗ trợ câu hoặc thiếu audited views, ghi `not_applicable`; không giả sử có intent cho mọi câu.
- Thu **ba nhánh code cho 1.019 câu còn lại** bằng chế độ code-only; mỗi slot tối đa một lần sinh và hai lần sửa. 300 câu cũ không bị sinh code lại. Hai nguồn model khác nhau được ghi trong provenance.
- Sau khi toàn bộ inference xong mới đọc gold train, phân nhóm candidate, replay code qua sandbox và ghép dữ liệu cũ. Không cho model đọc file answers.

25 chunk, tối đa100câu/chunk:14 intent và11 code. `code_001` chạy đầu tiên để đo tốc độ trên100câu được chọn phân bố theo business; không dùng gold khi chọn. Mỗi câu được ghi ngay và log tiến độ `[đã xử lý/tổng]`. Đáp án `abstain` trong intent-only là placeholder, không phải nhãn hay điểm.

## 1. Upload và chạy inference trên G4 hoặc A10040

Copy/merge **nội dung** `khoa/drive_upload_collect1319_v1/khoa` vào `MyDrive/ZAIC/khoa`. Mở `colab_collect1319.ipynb`, chọn GPU **G4 96GB** hoặc **A100 từ40GB** và Run all. Notebook tự chọn profile, chỉ load9B, không load4B.

Giữ sẵn trên Drive:

- `MyDrive/ZAIC_assets`: môi trường inference và model base đã lưu.
- `MyDrive/ZAIC/data_raw/train/data` hoặc `data_raw/train/train/data`.
- `MyDrive/ZAIC/khoa/results/lora_a100_20261108_023203_335385/`: `train_config.json`, `train_status.json` và thư mục `adapter_final/` đầy đủ. Nếu run adapter v1 mang tên khác, sửa `TRAIN_RUN_NAME`.

Để `RESUME_RUN_NAME=''` khi bắt đầu. Base và adapter được merge BF16 vào SSD tạm; quá trình merge thoát trước khi vLLM khởi động. Cần khoảng24GiB SSD trống ngoài model/assets. Ảnh hưởng LoRA áp dụng cho cả intent và code.

Mặc định `BENCHMARK_ONLY=False`: chạy đến hết hoặc tới giới hạn thời gian phiên. Nếu muốn chỉ đo100câu đầu trước, đặt `BENCHMARK_ONLY=True`. Sau khi hoàn thành100câu, notebook in tên run và kết thúc; mở lại với `RESUME_RUN_NAME` bằng tên đó, đặt `BENCHMARK_ONLY=False`. Xem `chunks/code_001/run_status.json` để lấy `wall_seconds`; không ngoại suy chính xác từ một nhóm nhỏ.

`MAX_SESSION_SECONDS=21600` (~6giờ) được kiểm tra **giữa các chunk**, không phải giới hạn cứng giữa một câu. Nếu sắp hết phiên, notebook dừng an toàn giữa chunk, ghi `partial`, tắt server rồi trảGPU. Colab cũng có thể ngắt đột ngột; những câu đã ghi được resume. Để tiếp tục, điền đúng `RESUME_RUN_NAME` và Run all trên **cùng loại profile**. Giữ `CHUNK_BUDGET_SECONDS`, adapter, code và dữ liệu như lần đầu; hash trong snapshot ngăn trộn hai cấu hình. Có thể đổi `MAX_SESSION_SECONDS` hoặc `BENCHMARK_ONLY` khi resume.

Nếu `run_status` báo lỗi, xem `chunks/<tên>/inference.log`, `start_servers.log` và `collection_status.json`. Một số trường hợp model timeout có thể được xử lý bằng repair/abstain; lỗi hạ tầng hoặc chunk hết global budget bị dừng để không coi placeholder là dữ liệu. Nếu chunk hết budget, resume cùng tên run và cấu hình để xử lý các câu còn lại. Không sửa file output thủ công. Chỉ chạy CPU postprocess khi `collection_status.json` là `completed`.

## 2. Lọc và replay bằng CPU

Mở `colab_process_collect1319.ipynb` với runtime **CPU** mới, sửa `RUN_NAME` thành tên run thu thập vừa hoàn thành, Run all. Cần có dataset cũ factored trên Drive, ưu tiên `khoa/lora_v2_train/dataset_factored.json`, nếu không có thì `khoa/lora_a100/dataset_factored.json`. Đây là các folder của những lần trước; không upload model hay 462 record lại.

Script kiểm hash code/dữ liệu train, rồi:

1. Phân tích từng lần sinh/chạy/sửa trong1.019 log code. Candidate chạy khớp gold và không có cờ rủi ro được đánh dấu provisional; unanswerable, literal output và prompt reconstruction mơ hồ để `records_pending_review.jsonl`.
2. Giữ chương trình lỗi hoặc không khớp trong `negative_attempts.jsonl`. Đây là negative **chờ review**, không tự biến thành nhãn đáp án sai hoặc cặp preference.
3. Kiểm intent đã thu: validator + grounded metric + gold train. Intent qua các kiểm tra được giữ provisional; lỗi và những câu không có intent được ghi riêng. Các ví dụ cố định trùng validation/test trong prompt intent cũ được loại khỏi prompt SFT mới.
4. Replay code provisional trên dữ liệu train gốc. Bản không chạy được được giữ trong báo cáo replay, không tự kết luận sai ngữ nghĩa vì phiên bản thư viện có thể khác.
5. Ghép records trước với code replay mới và intent provisional, bỏ ID trùng và cân bằng trọng số theo câu nguồn. Lưu `sft_experimental.jsonl`, `manifest.json`, provenance và hash model. **Chưa chứng minh ngữ nghĩa chỉ vì khớp gold trên một database.**

Nếu folder `khoa/results/pilot760_g4_9b_20261107_165207_203906/train/logs` còn trên Drive, script đọc thêm negative/error của 300 câu base cũ vào cùng artifact và ghi `model=base_9b_old_pilot`. Nếu thiếu folder này, script báo rõ: vẫn ghép được SFT cũ từ dataset factored, nhưng không tự tái tạo được negative cũ.

Nên xem `manifest.json`, `records_pending_review.jsonl`, `negative_attempts.jsonl` và `replay/manifest.json` trước khi train. Đặc biệt review các câu thiếu dữ liệu/unanswerable, 0/rỗng, ngày tháng, grain, join và công nợ. Nếu CPU ngắt, giữ `POSTPROCESS_NAME` và đặt `RESUME_POSTPROCESS=True`; replay đã ghi theo business được giữ, input/hash phải khớp. Nếu muốn làm lại độc lập, đổi `POSTPROCESS_NAME` và `TRAIN_BUNDLE_NAME`.

Notebook tạo sẵn folder `MyDrive/ZAIC/khoa/collect1319_training_bundle/khoa/lora_v2_train` **trực tiếp trên Drive**; không cần tải dữ liệu về máy rồi upload lại. Đây là dữ liệu thí nghiệm, không tự phê duyệt 44 record unanswerable đang chờ.

## 3. Train và eval

Mở notebook được in bởi bước CPU: `collect1319_training_bundle/khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb`. Dùng A10040/80. Nó warm-start từ adapter v1 (`--init_adapter`), optimizer/scheduler mới, rank16,1epoch, LR2e-5; ghi parent hash. A10040 dùngQLoRA NF4, A10080 dùngBF16 LoRA. Cần kiểm preflight kernel và backward mẫu dài nhất. Chưa benchmark hoặc xác nhận GPU trong phiên này.

Sau khi train hoàn tất, mở `khoa/colab_lora_v2_full631_a10040.ipynb`, sửa `TRAIN_RUN_NAME` theo runvừa train. Eval trên A10040: smoke20, rồi full631 gồm460residual+171direct; report so adapterv1 và base theo ID. Do flow inference đã sửa intent/probe, so v2 flowmới với v1 flowcũ không tách riêng hoàn toàn tác động training; chạy thêm v1 với cùngflowmới nếu cần xác nhận. Validation đã được xem nhiều lần và inference prompt cũ có ví dụ trùng validation/test, nên không gọi nó là holdout hoàn toàn sạch.

Nguồn training, model, số slot/repair, chi phí và quyết định nào cần review được lưu trong manifest. Không lấy điểm 100câu benchmark hoặc gold train làm bằng chứng generalization/private.
