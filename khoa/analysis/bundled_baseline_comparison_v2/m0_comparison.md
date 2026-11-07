# M0 comparison

Split: `khoa\drive_upload_extended_fast_v2_compare_ready\khoa\samples100_v2` (100 câu). Baseline cặp: `routes_v2`.

| Config | Đúng | Sai | Abstain | PA | verify calls | unreviewed | A đầu đúng/sai/không chạy | p50/p95 s |
|---|---:|---:|---:|---:|---:|---:|---|---|
| routes_v2 | 66 | 2 | 32 | 0.640 | 0 | 0 | 34/24/5 | 114.343/210.12 |
| v10_original | 63 | 7 | 30 | 0.560 | 0 | 0 | 29/23/7 | 144.34/300.042 |
| routes_v1 | 61 | 7 | 32 | 0.540 | 0 | 0 | 30/24/9 | 114.145/200.399 |

## Chuyển đổi so với baseline

- **v10_original**: abstain->correct 10, abstain->wrong 4, correct->abstain 10, correct->wrong 3, wrong->abstain 2
- **routes_v1**: abstain->correct 9, abstain->wrong 2, correct->abstain 10, correct->wrong 4, wrong->abstain 1

Với n=100, chênh PA dưới khoảng 0.05 nằm trong nhiễu sampling; ưu tiên đọc số câu chuyển đổi.
