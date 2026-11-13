# Chạy chẩn đoán và warm-start LoRA v2 trên Colab A100

> **Cập nhật 10/11/2026:** các mục 1–3 bên dưới mô tả vòng v2 trước đây. Run v2 đã hoàn tất 250 step. Quy trình hiện hành là continuation tại mục 4 và [HANDOFF_CONTINUATION_20261110.md](HANDOFF_CONTINUATION_20261110.md).

Đây là thí nghiệm. Lượt chẩn đoán, train v2 và đánh giá full phải chạy GPU; máy local trong phiên hiện tại chỉ có GPU 4 GB và chưa chạy được ba bước này.

## 1. Kiểm tra intent + probe với adapter v1

Copy/merge **nội dung** `khoa/drive_upload_lora_v2_eval_a10040_clean_v1/khoa` vào `MyDrive/ZAIC/khoa`. Mở `colab_lora_diagnostic_a10040.ipynb`, chọn A10040 runtime mới, Run all. Dữ liệu và model cũ phải còn:

- `MyDrive/ZAIC_assets` và `MyDrive/ZAIC/data_raw/train/data`.
- `MyDrive/ZAIC/khoa/results/lora_a100_20261108_023203_335385/adapter_final/`, cùng `train_config.json` và `train_status.json` của run đó.

Notebook nạp adapter v1, merge BF16 tạm trên SSD, chạy **39 câu = 13 hồi quy + 26 control**. Control chọn cố định, trải trên business và route: 6 code, 8 fast+code, 8 fast, 4 extended_fast. 13 câu được chọn dựa trên lỗi validation; PA trên39 câu **không phải ước lượng tổng quát**. Không chạy lại full631 trong bước này.

Đã replay parser/grounding trên 49 raw intent lỗi `compare_filters` của run v1: 5/49 sau khi bỏ giá trị so sánh rỗng qua được validation và đồng thuận rule intent; 44/49 vẫn bị từ chối. Đây là kiểm tra cục bộ trên log, chưa chứng minh 5 đáp án cuối đúng hoặc dự đoán hiệu quả của lượt retry mới.

Mở `khoa/results/lora_diag39_a10040_<timestamp>/analysis/diagnostic_report.json`. `groups.regression13` và `control26` cho outcome trước/sau trên cùng ID. Logs ghi thêm `queue_seconds` và `service_seconds`; một số lỗi có thể dừng ở queue hoặc trong request. Source hashes của flow đã sửa nằm ở `lora_eval/updated_sources.json`; so với log cũ phải tính đến việc prompt, retry intent và queue đều đã đổi.

Nếu bị ngắt, điền tên run vào `RESUME_RUN_NAME` trong notebook rồi chạy lại trên runtime mới. Snapshot yêu cầu cùng adapter, source, split và cấu hình; không resume run G4 hoặc run flow cũ sang run này.

## 2. Warm-start v2

Copy/merge `khoa/drive_upload_lora_v2_train_a100_clean_v1/khoa` vào `MyDrive/ZAIC/khoa`. Mở `khoa/lora_v2_train/colab_train_lora_v2_a100.ipynb`, chọn A10040 hoặc A10080 rồi Run all. GPU40 tự chọn QLoRA NF4; GPU80 tự chọn BF16 LoRA. Hai cách dùng cùng adapter khởi đầu nhưng không hoàn toàn giống nhau về số học.

Trainer nạp **base Qwen3.5-9B đúng revision + adapter v1 trainable**, sau đó tạo optimizer/scheduler mới. Mặc định 1 epoch, rank16, learning rate `2e-5`, gradient accumulation16. Không nạp adapter lên bản đã merge. Resume chỉ dùng cho checkpoint của chính run v2; để trống `RESUME_RUN_NAME` khi bắt đầu v2.

Dataset thử nghiệm có **763 records / 471 câu nguồn**: 462 code/repair v1, 300 intent từ 18 business train, 1 unanswerable dựa trên coverage. Intent được sinh từ rule và đối chiếu gold trên một database; chưa được chứng minh đúng ngữ nghĩa tổng quát. Một mẫu unanswerable này đã replay sandbox và kiểm fixture ngoài coverage, trong coverage có doanh thu, trong coverage có 0. **44 records unanswerable còn lại vẫn chờ kiểm chứng**; một mẫu đã kiểm không đủ để nói đã bao phủ unanswerable. Các records v1 cũng vẫn mang hạn chế kiểm chứng đã ghi từ trước.

Các ví dụ cố định trong prompt inference trước đây có câu trùng validation/test; các ví dụ đó được loại khỏi input intent SFT mới. Điều này không xóa được ảnh hưởng sẵn có lên baseline/inference: không xem validation hiện tại là hoàn toàn sạch.

Notebook cài kernel train trong venv riêng và kiểm CUDA forward/backward trước khi tải model. Kernel và warm-start chưa được chạy thử trên GPU trong phiên này. Nếu cài kernel/build hoặc smoke thất bại, giữ log và dừng, không tự bỏ kiểm tra. Kết quả mới: `khoa/results/lora_v2_a100_<timestamp>/adapter_final`, cùng `train_config.json` và `train_status.json`. Ghi lại tên run để eval.

## 3. Đánh giá v2 full631

Trong gói ở bước1, mở `colab_lora_v2_full631_a10040.ipynb`, sửa `TRAIN_RUN_NAME` thành tên run v2 thật, chọn A10040 runtime mới, Run all. Notebook chạy smoke20 rồi full631 và lưu `analysis/lora_eval_report.json`. Báo cáo so cả base cũ và prediction adapter v1 theo ID; do v2 còn đổi flow, so trực tiếp v2 mới với v1 flow cũ không tách được hoàn toàn ảnh hưởng của training và intent/probe. Muốn tách riêng, chạy adapter v1 full631 với cùng flow mới làm đối chứng bổ sung.

Không nạp 4B. Giữ nguyên ba slot, tối đa hai repair mỗi slot, vote, context và budget từng câu. Không đổi source/adapter giữa chừng khi resume. Không nộp public chỉ dựa vào điểm39câu.

## 4. Continuation sau run 250-step và test554 collection

Parent: `results/lora_v2_a100_20261109_111710_122053/adapter_final`. Parent đã hoàn tất 250 optimizer steps trên3.989 records.

Dataset continuation có1.618 records/725 source:1.218 record mới từ405 test residual đã gold-filter/replay và400 rehearsal. SHA256 đầu ra: `12751fa47faf21a823a992e476a8768c8a79323c20545e25b66f8e1859c17623`. Test554 đã trở thành training source và không được dùng làm evaluation.

Mở notebook trong `MyDrive/ZAIC/khoa/test554_continuation_training_bundle/khoa/lora_v2_train/`. Khuyến nghị A10080 để trainer `mode=auto` chọn BF16 LoRA. Cấu hình: rank16, LR`1e-5`, grad accumulation16,1epoch, khoảng102 optimizer steps. Dùng `--init_adapter` từ parent adapter_final và optimizer/scheduler mới. Không resume checkpoint250 vì data SHA khác; chỉ resume checkpoint của chính run continuation nếu bị ngắt.

Sau train, eval cả adapter250 và continuation bằng cùng source trên validation631. Báo full631/residual460/code-fixed139, transitions, route/family, candidate oracle và wrong/abstain. Không dùng test554. Checkpoint100 từng đạt605 đúng/10 sai/16 abstain, PA0.942948; đây là mốc regression cần giữ bên cạnh adapter v1 PA0.928685 và base PA0.922345.
