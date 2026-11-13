# Training artifacts kept outside Git

Các split nhỏ, manifest và code sinh dữ liệu được commit. Corpus SFT lớn và log model được giữ local/Drive, không đưa vào Git vì có thể tái tạo và làm repository phình hàng trăm MB.

## Artifact còn dùng

| Artifact | Trạng thái | Số liệu / hash chính |
|---|---|---|
| `pilot_records_v1` | Giữ local; nguồn cho adapter v1 | 473 provisional, replay đạt 462 record từ 212 câu; `sft_replayed.jsonl` được đóng gói lossless trong run train v1 |
| `pilot_v2_experimental_clean` | Giữ local, chưa được coi là semantic-approved | 763 record: 462 v1 + 300 intent + 1 unanswerable; SHA256 `sft_v2.jsonl`: `a4f0321a674e6426c18738fc3dedc5c87f40ee4eb8f1f18af0816c34e5b5b0c5` |
| `collect1319_v1` | Commit | Split đóng băng: 1.319 intent, 1.019 code mới, 300 code cũ được tái sử dụng |
| `collect_test554_v1` | Commit split/manifest nhỏ; log và SFT ở Drive | 405 residual test đã collect code+intent; 887 code replay +331 intent =1.218 records mới, SHA `38ae7ef3...fb96b` |
| `test554_continuation_training_bundle` | Giữ trên Drive; không commit corpus/model | 1.618 records/725 sources =1.218 mới +400 rehearsal; generation888/repair269/intent461; SHA `12751fa47faf21a823a992e476a8768c8a79323c20545e25b66f8e1859c17623` |
| `lora_v2_a100_20261109_111710_122053` | Giữ nguyên trên Drive | 3.989 records,250 optimizer steps; có checkpoint0250+adapter_final; checkpoint250 chưa eval tại thời điểm10/11 |

## Artifact đã loại

- `pilot_v2_provisional`: 1.909 record, chứa fixed intent examples trùng validation/test; SHA dataset cũ `21d7edc629f5da29a6c2bfca3d1affc1ae6b4cb79440985967df067c11f91923`.
- `pilot_v2_experimental`: 763 record nhưng prompt intent chưa loại các ví dụ trùng; SHA dataset cũ `a56e86ef1dd5c9751651476902b23111e20e30b466a48057be4a2f39cc328eb6`.

Hai artifact trên mang nhãn `DO_NOT_USE` và đã được xóa khi dọn repo ngày 09/11/2026. Không khôi phục chúng để train.

## Tái tạo

- Trích candidate: `khoa/tools/build_pilot_training_records.py`.
- Replay: `khoa/tools/replay_pilot_training_records.py`.
- Dữ liệu v2 sạch: `khoa/tools/build_lora_v2_data.py` và `khoa/tools/finalize_lora_v2_data.py`.
- Thu thập vòng 1.319: xem `khoa/COLLECT1319_GUIDE.md`.
- Thu test554/continuation và ranh giới leakage: xem `khoa/HANDOFF_CONTINUATION_20261110.md`.

Log GPU thật nằm trong `khoa/results/` và bị Git ignore. Không xóa run250, run collect-test554, postprocess hoặc training bundle continuation trước khi eval/đóng băng private. Test554 đã trở thành training source, không còn là holdout.
