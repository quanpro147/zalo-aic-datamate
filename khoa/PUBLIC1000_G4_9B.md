# Public1000 trên G4 — chỉ Qwen3.5-9B

Gói hiện tại: `drive_upload_g4_public1000_9b/khoa`, khoảng 0.85 MiB, không ZIP,
không model, không bảng dữ liệu. Có kèm questions/calendar/rulebook public nhỏ.

## Upload và chạy

1. Copy/merge nội dung gói vào `MyDrive/ZAIC/khoa`, ghi đè file trùng tên.
2. Giữ `MyDrive/ZAIC_assets` đã prepare. Giữ dữ liệu public ở
   `MyDrive/ZAIC/data_raw/public_test/data/dev_...` (không phải sample train).
3. Mở **colab_public1000_g4_9b.ipynb** từ gói, chọn G4 96GB.
   Dùng runtime mới để không còn server 4B hoặc CUDA allocations của run trước.
4. Giữ `RESUME_RUN_NAME=''`, Run all. Thay ROOT nếu Drive đặt tên khác ZAIC.

Không cần chạy lại prepare_assets nếu wheels cũ còn tương thích. Restore chỉ fetch
checkpoint coder đã ghim revision, không tải 4B và không xóa checkpoint 4B cũ trên Drive.
Compile cache có key riêng cho GPU/profile/model; lần đầu profile mới có thể compile lại.

Nếu bị ngắt, điền đúng tên run `public1000_g4_9b_...` vào RESUME_RUN_NAME rồi Run all
trên runtime G4 mới, giữ nguyên source/config. Workflow tiếp tục các ID chưa ghi.
Nếu đổi source/profile/worker sau khi run bắt đầu, phải tạo run mới.

## Cấu hình

| Tham số | Giá trị |
|---|---:|
| Model server | Chỉ coder 9B, BF16 |
| GPU profile | g4_coder, chỉ G4 >=90000 MiB |
| Context | 32768 tokens |
| KV cache coder | 64 GiB, cấp theo byte tuyệt đối |
| GPU utilization target | 0.90, có chặn theo VRAM thực còn trống |
| Pool cap / process guard | 88 / 88 GiB |
| Runtime reserve + startup reserve | 8192 + 1024 MiB |
| Prefill / max_num_seqs | 8192 / 12 |
| Question workers / HTTP in-flight | 8 / 8 |
| Code slots / repair | 3 / tối đa 2 repair mỗi slot |
| Time budget mỗi câu | 360 giây |
| Tổng inference budget | 21600 giây (6h), chưa gồm startup/smoke/restore |

KV cũ là 16 GiB cho coder khi cùng chạy 4B; profile này dành thêm bộ nhớ cho
prefix/KV của 9B. Giữ prefill8192 đã dùng trên G4, tăng workers6→8; không đổi dtype
hoặc giảm context để đổi lấy tốc độ. Ước lượng weights/non-torch18.95 + activation2.08
+ KV64 = khoảng 85.03 GiB; cần xem footprint đo thật và VRAM monitor khi chạy.
Đây là cấu hình đề xuất có headroom, chưa phải throughput benchmark trên GPU thật.

vLLM cho phép cấp KV theo byte và điều chỉnh concurrency/prefill; tăng KV không
tự động làm token decode nhanh hơn. Nguồn: [serve arguments](https://docs.vllm.ai/en/latest/cli/serve/),
[vLLM optimization](https://github.com/vllm-project/vllm/blob/main/vllm/docs/configuration/optimization.md).
Profile G4 này không chứng minh model vừa ngân sách VRAM32GB của máy chấm.

## Luồng chạy và vai trò 4B

Đây là full pipeline, không bật code_only:

```text
Contract fast đủ điều kiện → trả trực tiếp
Không đủ → rule intent + 9B normalize/intent
Hai intent đồng thuận và không cần đối chiếu → metric runtime
Bất đồng/cần đối chiếu → 3 slot code vote (có các metric candidate phù hợp)
Không có fast phù hợp → 3 slot code vote
```

Hai slot Python và một slot typed SQL vẫn do cùng 9B sinh. Giữ threshold2,
zero/empty threshold3, ít nhất2 family. Toàn bộ lượt đầu sinh trước vòng repair.

4B trước đây còn phân xử intent và chọn ứng viên shadow. Bản này bỏ cả hai:
không restore model 4B, không server/PID 4B, không endpoint health check 4B,
warmup chỉ coder và no_verifier được truyền xuống Agent. Intent bất đồng dùng
nhánh code vote hiện có thay cho intent_verify. Selector shadow bị tắt.

## Kết quả để nộp

Notebook in FILE NỘP và lưu:

`MyDrive/ZAIC/khoa/results/public1000_g4_9b_<timestamp>/submission.jsonl`

Chỉ nộp file 1000 dòng đó. Không ghi đè submission0.455 hoặc SUBMIT_PUBLIC hiện tại.
`submission_manifest.json` kiểm tra đủ ID/thứ tự/định dạng.
`public_summary.json` ghi path, loại đáp án, lỗi, số lần gọi model và kiểm tra
không có verifier. Có bộ đếm [đã xử lý/tổng số] khi stage/precache/inference/summary.

Không có gold public nên không có PA local; cần nộp để lấy điểm.
Nếu global_budget_abstains > 0, file đủ1000 dòng nhưng các câu cuối chưa được giải;
đọc log trước khi kết luận chất lượng. Chưa có thời gian full1000 đo được với
profile này; ngân sách6h là trần inference, không phải cam kết thời gian hoàn tất.

Sau khi xong hoặc inference lỗi, notebook lưu debug/cache, dừng owned servers,
flush Drive và trả GPU như workflow trước. Kiểm tra run/status trước khi nộp.
