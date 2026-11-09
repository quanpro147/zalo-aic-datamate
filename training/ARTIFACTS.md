# Training artifacts kept outside Git

Các split nhỏ, manifest và code sinh dữ liệu được commit. Corpus SFT lớn và log model được giữ local/Drive, không đưa vào Git vì có thể tái tạo và làm repository phình hàng trăm MB.

## Artifact còn dùng

| Artifact | Trạng thái | Số liệu / hash chính |
|---|---|---|
| `pilot_records_v1` | Giữ local; nguồn cho adapter v1 | 473 provisional, replay đạt 462 record từ 212 câu; `sft_replayed.jsonl` được đóng gói lossless trong run train v1 |
| `pilot_v2_experimental_clean` | Giữ local, chưa được coi là semantic-approved | 763 record: 462 v1 + 300 intent + 1 unanswerable; SHA256 `sft_v2.jsonl`: `a4f0321a674e6426c18738fc3dedc5c87f40ee4eb8f1f18af0816c34e5b5b0c5` |
| `collect1319_v1` | Commit | Split đóng băng: 1.319 intent, 1.019 code mới, 300 code cũ được tái sử dụng |

## Artifact đã loại

- `pilot_v2_provisional`: 1.909 record, chứa fixed intent examples trùng validation/test; SHA dataset cũ `21d7edc629f5da29a6c2bfca3d1affc1ae6b4cb79440985967df067c11f91923`.
- `pilot_v2_experimental`: 763 record nhưng prompt intent chưa loại các ví dụ trùng; SHA dataset cũ `a56e86ef1dd5c9751651476902b23111e20e30b466a48057be4a2f39cc328eb6`.

Hai artifact trên mang nhãn `DO_NOT_USE` và đã được xóa khi dọn repo ngày 09/11/2026. Không khôi phục chúng để train.

## Tái tạo

- Trích candidate: `khoa/tools/build_pilot_training_records.py`.
- Replay: `khoa/tools/replay_pilot_training_records.py`.
- Dữ liệu v2 sạch: `khoa/tools/build_lora_v2_data.py` và `khoa/tools/finalize_lora_v2_data.py`.
- Thu thập vòng 1.319: xem `khoa/COLLECT1319_GUIDE.md`.

Log GPU thật nằm trong `khoa/results/` và bị Git ignore. Trước khi xóa log, giữ bản trên Drive vì postprocess 1.319 có thể đọc lại negative attempts của pilot 300 câu.
