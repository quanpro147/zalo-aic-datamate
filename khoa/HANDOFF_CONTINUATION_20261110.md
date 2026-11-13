# Bàn giao sau LoRA 250-step và test554 continuation

Ngày chốt ngữ cảnh: **10/11/2026**. Đây là tài liệu đầu tiên cần đọc khi tiếp tục bằng Claude hoặc agent khác. Khi mâu thuẫn với tài liệu cũ, tài liệu này và artifact hash bên dưới được ưu tiên.

## 1. Trạng thái đã hoàn thành

### LoRA v2 trên partition train gốc

- Run: `khoa/results/lora_v2_a100_20261109_111710_122053` trên Google Drive.
- Dataset: 3.989 records, một epoch, `grad_accum=16`, tổng **250 optimizer steps**.
- Run đã hoàn tất và có cả `checkpoint-0250/` lẫn `adapter_final/`.
- Base: `Qwen/Qwen3.5-9B` revision `c202236235762e1c871ad0ccb60c8ee5ba337b9a`.
- Đây là warm-start từ adapter v1, không phải train full weights.
- Checkpoint 100 đã được eval trước đây; checkpoint 250 **chưa có kết quả full631 được ghi nhận trong repo tại thời điểm bàn giao**.

Kết quả checkpoint 100 trên validation631:

| Model | Đúng | Sai | Abstain | PA |
|---|---:|---:|---:|---:|
| Base cùng regression | 592 | 10 | 29 | 0.922345 |
| Adapter v1 reference | 592 | 6 | 33 | 0.928685 |
| LoRA v2 checkpoint100 | **605** | 10 | 16 | **0.942948** |

Checkpoint100 tăng coverage nhưng vẫn còn 10 câu sai; selector/answerability và code path là nút thắt. Không được suy ra checkpoint250 tốt hơn nếu chưa eval cùng pipeline.

### Collection từ test554

Split gốc có 554 câu thuộc 6 business. Trước đó 149 câu extended-fast đã được mở gold/audit và giải đúng; 405 câu residual vừa được chạy collection đầy đủ:

- 405/405 code questions, ba family code, tối đa hai repair/slot.
- 405/405 intent observations.
- 12/12 chunks hoàn tất.
- Collector là **adapter v1**, không phải adapter 250-step. Điều này chấp nhận được vì chỉ candidate gold-match và replay thành công mới được giữ.

Postprocess 405 residual:

| Artifact | Số lượng |
|---|---:|
| Code provisional | 894 |
| Code replay thành công | **887** |
| Code pending bị loại | 48 |
| Negative attempts bị loại | 536 |
| Intent matched | **331/405** |
| Intent không quan sát/invalid | 66 |
| Intent rejected/pending | 8 |
| SFT mới | **1.218 records / 376 source questions** |

Hash SFT mới: `38ae7ef3244a9622525f6afaa9a2f151e7936b5ab2dfce0552e28ca3e69fb96b`.

29/405 source questions không tạo được positive record. Không giả định chúng đã được học; nhóm này có thể chứa hard/unanswerable và cần audit riêng nếu continuation chưa đủ tốt.

### Dataset continuation cuối

Dataset mới được ghép với 400 rehearsal records chọn tất định từ dataset 3.989 records cũ:

```json
{
  "version": "continuation-sft-v1",
  "new_records": 1218,
  "rehearsal_records": 400,
  "records": 1618,
  "sources": 725,
  "tasks": {"generation": 888, "repair": 269, "intent": 461},
  "output_sha256": "12751fa47faf21a823a992e476a8768c8a79323c20545e25b66f8e1859c17623"
}
```

- New records chiếm 75,3% số dòng, rehearsal 24,7%.
- Trainer cân bằng loss theo `source_id`; 376 source mới và khoảng 349 source rehearsal tạo ảnh hưởng gần 52/48 theo source, không phải 75/25 theo dòng.
- `semantic_review_complete=false`: gold-match + replay là bộ lọc mạnh nhưng chưa phải chứng nhận ngữ nghĩa thủ công.
- 48 pending, 536 negative và 8 intent rejected **không nằm trong dataset train**.

## 2. Ranh giới dữ liệu sau quyết định dùng test để train

- `train` 1.815 câu: đã dùng để phát triển/thu dữ liệu/train.
- `test` 554 câu: **không còn là test/holdout**. 149 direct đã mở gold và 405 residual đã gold-filter thành SFT.
- `validation` 631 câu: chưa được đưa vào SFT continuation này nhưng đã được xem và dùng chọn checkpoint nhiều lần; chỉ gọi là **regression set**, không tuyên bố generalization sạch.
- Public1000: không có gold theo ID; leaderboard chỉ cho PA tổng.
- Private test: nguồn đánh giá cuối duy nhất còn chưa mở.

Không báo điểm trên test554 sau continuation. Không dùng bất kỳ câu nào trong test554 để chọn threshold rồi gọi đó là đánh giá độc lập.

## 3. Cấu hình continuation train cần chạy

Training bundle được CPU notebook tạo tại:

`MyDrive/ZAIC/khoa/test554_continuation_training_bundle/khoa/lora_v2_train/`

Notebook: `colab_train_lora_v2_a100.ipynb`.

Phải kiểm tra trước khi Run all:

```python
PARENT_RUN_NAME='lora_v2_a100_20261109_111710_122053'
```

và command phải có:

```text
--init_adapter .../adapter_final
--learning_rate 0.00001
--epochs 1
--grad_accum 16
--rank 16
```

Khuyến nghị **A100 80GB**, trainer `mode=auto` sẽ chọn BF16 LoRA. Log phải ghi `effective_mode: lora`, không phải `qlora`. Với 1.618 records sẽ có `ceil(1618/16)=102` optimizer steps.

Đây là run mới với optimizer/scheduler mới. **Không** dùng `--resume checkpoint-0250`, vì SHA dataset đã đổi. `--resume` chỉ dùng nếu chính run continuation 102-step bị ngắt.

## 4. Việc Claude cần làm ngay sau khi continuation train xong

1. Xác minh `train_status.json` là completed, adapter load được, data SHA là `12751f...17623`, parent identity trỏ đúng adapter_final 250-step và mode là BF16 LoRA trên A10080.
2. Giữ nguyên checkpoint cuối và ít nhất checkpoint giữa; không xóa run 250-step.
3. Eval **adapter 250-step** và **adapter continuation** trên cùng source, cùng A10040/A10080 inference profile và cùng validation631. Nếu eval 250 đã tồn tại thì kiểm hash trước khi tái sử dụng.
4. Source eval phải bao gồm extended-fast guard mới nhất. Không so model bằng hai phiên bản parser/contracts khác nhau.
5. Báo ít nhất: C/W/A và PA full631; residual460; code-fixed139; route breakdown; transition so với checkpoint100 và 250; candidate oracle; family decomposition/SQL/pandas; lỗi unanswerable.
6. Chỉ giữ continuation nếu PA/precision không giảm đáng kể và không tạo hồi quy hệ thống ở direct/extended-fast. Một điểm tổng tăng nhưng số wrong tăng mạnh cần xem là rủi ro private.
7. Không eval hay tune tiếp trên test554. Dùng 29 source không có positive record chỉ để audit/thiết kế dữ liệu vòng sau, không để báo điểm.
8. Chỉ chạy public1000 sau khi validation regression cho tín hiệu tốt. Giữ submission base 9B PA0.560 làm mốc công khai.

## 5. Mốc public cần phân biệt

| Submission | PA | Ý nghĩa |
|---|---:|---|
| Full agent 9B-only base | **0.560** | Public tốt nhất của full pipeline đã báo |
| Extended-fast guard v2 | 0.476 | Deterministic diagnostic |
| Extended-fast guard v3 | 0.480 | Deterministic diagnostic |
| Extended-fast guard v4 | **0.483** | Deterministic diagnostic tốt nhất |

V4 không thay thế base0.560 vì phạm vi phát hành khác nhau. PA leaderboard là `(correct-wrong)/1000`; abstain bằng 0.

## 6. 4B selector là hướng tùy chọn, chưa phải flow hiện hành

9B + 4B khoảng 13B, dưới giới hạn 15B nếu luật tính tổng unique model parameters. Tuy nhiên 4B chưa được chứng minh hữu ích trong flow mới. Nếu thử, chỉ cho 4B chọn giữa các candidate đã execute hợp lệ khi vote abstain; không cho tạo đáp án mới và không phát hành khi mọi candidate lỗi. Phải ablation riêng trước khi đưa vào private.

## 7. Artifact cần giữ trên Drive

- `results/lora_v2_a100_20261109_111710_122053/` gồm `adapter_final`, checkpoint250, config/status/log.
- Run `collect_test554_*` hoàn tất và `postprocess_v1/`.
- `test554_continuation_training_bundle/` cùng `DATA_MANIFEST.json`, `UPLOAD_MANIFEST.json`.
- `collect1319_training_bundle/.../dataset_factored.json` vì là nguồn rehearsal, SHA `40e86a1d7b3f4dbde372044cc795d8316cdedf14a169121b925b65030a5214d7`.
- Public submissions và điểm đã báo trong kế hoạch.

Không commit model weights/log lớn lên Git. Commit tài liệu, code builder, manifests nhỏ và source hashes.
