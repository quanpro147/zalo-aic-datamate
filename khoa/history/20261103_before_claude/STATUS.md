> Bản lưu trước khi bàn giao Claude ngày 2026-11-03. Chỉ để tra lịch sử; đọc HANDOFF.md hiện hành ở thư mục khoa/ để tiếp tục.

# Trạng thái DataMate

> **Run H200 mới nhất đã hoàn tất (2026-11-03): 100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](../../analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

## Bản hiện hành: context / checked tools / probe (2026-11-03)

Đã nối cả ba hướng vào inference; chi tiết API, flow và giới hạn: [CONTEXT_TOOLS_PROBE.md](../../CONTEXT_TOOLS_PROBE.md). Đường nhanh giữ nguyên; khi vào đường code mới đo evidence khóa/grain/join và gọi tối đa 1 lượt 9B probe (3 checks, không thinking, 512 output token, xử lý local tổng 5 giây). Sau đó vẫn mặc định 2 lượt code / 1 verify trong 300 giây. Sandbox có `tools.merge/debt/lot_balance/count_events`, audit riêng và chặn đáp án khi hợp đồng thất bại.

Nghiệm thu CPU: **146/146 tests**, unittest **20,570 giây**; thêm **29 test synthetic**. CLI mock100 dùng dữ liệu hoàn toàn tự tạo: **100 rows / 100 logs / 0 lỗi**, wall **20,781 giây**. Không đọc gold hoặc thêm luật từ public trong đợt này. **Chưa có kết quả model thật của bản mới**, không coi mock là điểm chính xác. Hash 6 file GPU/Colab/H200 giữ nguyên, không chạy GPU local/remote. Logs và receipts: `validation/context_tools_probe_*`.

Bước tiếp: người dùng chạy Colab với source mới, xuất debug bundle để đo probe/tools thực sự được dùng và chất lượng/latency. Những mốc phía dưới là lịch sử, không phải trạng thái kiểm chứng của bản mới.

> Cập nhật sau run100 (2026-11-03): H200 có profile riêng **KV 11/8 GiB**, smoke peak **29.05/17.26 GiB**; Colab giữ nguyên GPU config. Đã thêm grounding entities/shift/calendar và policy đối chiếu thận trọng; **117/117 CPU tests đạt**. Chưa đo PA của bản logic mới; PA 0.48 là run trước các sửa này. Chi tiết nguyên nhân, thay đổi, giới hạn và kế hoạch tránh overfit: [IMPROVEMENT_PLAN.md](../../IMPROVEMENT_PLAN.md). Các snapshot cũ dưới đây giữ làm lịch sử.

> Trạng thái mới nhất 2026-11-03: **H1-H4 hoàn tất**. H200 train100: **66 đúng / 18 sai / 16 abstain, PA 0.48**, inference 1474.328 giây. Đỉnh VRAM 9B **24.23 GiB**, 4B **10.76 GiB**, trần mỗi model 30 GiB; đã dừng hai server, dọn remote và tunnel. **107/107 test CPU** đạt. Xem [phân tích đầy đủ](../../analysis/h200_train100_bounded_20261103.md) và [receipt](../../validation/h200_acceptance.json). Các mục ghi đang chạy/chưa kiểm bên dưới là nhật ký mốc cũ; bước tiếp theo là P1 và bảo vệ fast khi selector mâu thuẫn, chưa triển khai.

Cập nhật 2026-11-03. Code/artifact nằm trong `khoa/`. Đọc theo thứ tự: [HANDOFF.md](../../HANDOFF.md) (việc cần làm) → [AGENT_FLOW.md](../../AGENT_FLOW.md) (flow hiện tại và flow đích) → file này → [A10080_SETUP.md](../../A10080_SETUP.md) (Colab).

## Kết quả model thật

| Run | Phần cứng | Đúng / sai / abstain | PA | Wall 100 câu | Ghi chú |
|---|---|---|---:|---:|---|
| qwen100_20261102_162609_277432 | A100 40GB | 0 / 0 / 100 | 0 | – | 4B OOM; runner cũ ghi abstain. [Phân tích](../../analysis/qwen100_20261102_162609_277432.md) |
| qwen100_20261102_173949_262542 | A100 80GB | 30 / 7 / 63 | 0.23 | 900 giây | 8 worker; 46 lỗi format review; 9B chiếm 43.6 GiB (không vừa card 32GB). [Phân tích](../../analysis/qwen100_20261102_173949_262542.md) |
| qwen100_20261103_025723_858118 | A100 40GB, chung card | 40 / 17 / 43 | 0.23 | 2799 giây | Flow cũ (plan). VRAM 25.62 + 10.12 = 35.74 GiB. [Phân tích](../../analysis/qwen100_20261103_025723_858118.md) |
| **qwen100_20261103_075509_622101** | **A100 40GB, chung card** | **52 / 1 / 47** | **0.51** | **1286 giây** | Flow mới. Đường nhanh 52/53 đúng; đường code 47/47 abstain (4B trả `fix` 136/136). VRAM 23.41 + 10.12 = 33.53 GiB. [Phân tích](../../analysis/qwen100_20261103_075509_622101.md) |

### Kết luận từ run025723 (flow cũ; chi tiết trong file phân tích)

1. **9B sinh code sai là nút thắt.** 49/100 câu không có lần execute nào đúng. Doanh thu đúng 0/7, trong khi helper viết tay khớp 18/18 trên train.
2. **4B review kém.** Bác 47/88 đáp án đúng, duyệt 22/111 đáp án sai. 46 review bị cắt ở 1024 token.
3. **Plan + plan_verify** tốn 21% thời gian model; 4B bác 70/100 plan mà không cải thiện kết quả.
4. 18 câu hết 300 giây. Mô phỏng các chính sách chọn đáp án khác đều ≤ 0.23.

→ Người dùng đã chốt hướng mới: **bỏ plan/plan_verify**, thêm **đường nhanh** (lớp ngữ nghĩa + intent JSON + hàm metric đã kiểm chứng trên train), giữ sinh code làm dự phòng. Xem [AGENT_FLOW.md §2](../../AGENT_FLOW.md) và [HANDOFF.md](../../HANDOFF.md).

## Đã triển khai (source hiện tại)

| Thành phần | Hiện trạng |
|---|---|
| Loader/cleaning | CSV/Excel(calamine)/SQLite, chuẩn hoá tiền/ngày/trạng thái, gộp sheet, bỏ dòng trùng trong đơn, cache pickle `CACHE_VERSION=v12`; `precache.py` |
| Profiler/SOP/time | Schema, mẫu, date bounds, mentions; `classify`, `parse_time_expr`, ví dụ code |
| Helpers | Periods, valid_orders/order_flags, count_orders, debt_by_order, checked_merge, shift_mask, round/pct, khớp tên, answer()/unanswerable() |
| Agent | Không còn plan. 9B `normalize` → đường nhanh: parser luật (câu gốc, không ra thì câu chuẩn hoá) + 9B `intent` (câu gốc) → lệch thì 4B `intent_verify` → `metrics.run`; câu hard/kết quả nghi ngờ chạy thêm đường code để đối chiếu. Đường code: tối đa 2 lần sinh code, 4B verify 1 lần. Xem [AGENT_FLOW.md](../../AGENT_FLOW.md) |
| Lớp ngữ nghĩa / metric | `semantic.py` (view chuẩn + audit, cache `.semantic-v1.pkl` theo hash source), `metrics.py` (nhóm 1), `intent_rules.py`, `rule_variants.py` (tắt đường nhanh khi rulebook runtime khác train/public) |
| Contracts | Strict JSON schema cho normalize/intent/intent_verify/verify/select; issues ≤ 2 × 200 ký tự; verify không sửa format (1 lời gọi), hỏng/cắt → không có kết quả |
| LLM client | Thinking chỉ ở `code`/`verify`; tự giảm `max_tokens` một lần khi vLLM báo vượt context; lưu `reasoning` vào log; header `Authorization` từ `LLM_API_KEY` (chưa test) |
| Sandbox | Linux: worker giữ bảng theo business + fork mỗi lần chạy; timeout 20 giây |
| Runner | 6 worker, inflight 6, mỗi câu 300 giây, ghi submission + fsync từng câu, resume, dừng khi server chết |
| Launcher | BF16, text-only, prefix cache, KV tuyệt đối (`--kv-cache-memory-bytes`), đo footprint thật, PATH có venv/bin, `VLLM_USE_FLASHINFER_SAMPLER=0`, warmup chat/schema |
| VRAM monitor | NVML theo process family, ngưỡng 30 GiB cho mỗi model |
| Setup Colab | Wheels/venv khôi phục từ Drive (dò môi trường tương thích, `uv pip check`); **model tải thẳng từ Hugging Face** xuống SSD (`setup_colab.py fetch-model`), ghim revision theo `ZAIC_assets/models/manifest.json` nếu có |
| Evaluation | `evaluate.py` theo README §5; `samples100/` cố định (seed 2026, 30 business, 8 kiểu) |
| Docker | Có `predict.sh`; chưa build image (T6 hoãn) |
| Chạy trên H200 | `khoa/remote/h200.sh` + `remote_ops.sh`: H200 chỉ chạy 2 server vLLM trong folder được phép, nối local qua SSH tunnel. **Đã viết, chưa chạy.** Xem [H200_SETUP.md](../../H200_SETUP.md) |

## Cấu hình hiện hành

Nguồn sự thật: `runtime_profiles.py` (`MODEL_BUDGET` dùng chung mọi profile). Người dùng chốt **BF16, KV 9B 6 GiB + 4B 1.5 GiB, 6 worker**.

| Tham số | a10040 (A100 40GB, chung card) | a10080 | conservative (2 × 32GB, mỗi model một card) |
|---|---:|---:|---:|
| Workers / inflight / max_num_seqs | 6 / 6 / 6 | 6 / 6 / 6 | 6 / 6 / 6 |
| Context / prefill coder, verifier | 32768 / 2048, 2048 | như trái | như trái |
| KV tuyệt đối coder / verifier | 6 / 1.5 GiB | 6 / 1.5 GiB | 6 / 1.5 GiB |
| Pool cap (ngưỡng kiểm tra lúc khởi động) | 26.5 / 13 GiB | 29 / 24 GiB | 29 / 24 GiB |
| Startup / runtime reserve | 256 / 512 MiB | 1024 / 6144 MiB | 768 / 2048 MiB |

Khác:

- Thinking **chỉ bật ở `code` (9B) và `verify` (4B)**; `normalize`, `intent`, `intent_verify`, `select` tắt thinking, temperature 0 (người dùng chốt 2026-11-03). vLLM chạy `--reasoning-parser qwen3`; warmup thử cả 6 stage và báo lỗi nếu stage thinking không trả về reasoning.
- Sampling khi thinking: temperature 0.6, top_p 0.95, top_k 20, presence_penalty 0, seed 0 (preset "precise coding" của model card; greedy dễ lặp vô hạn khi thinking). `--no_thinking` quay về thinking tắt, temperature 0.
- Mỗi câu 300 giây; mỗi lần execute 20 giây; đường code tối đa 2 lần sinh code, 4B verify 1 lần (`run.py --max_retries 1`).
- max_tokens: normalize 192, intent 256, intent_verify 256, select 256, verify 384 + 2048 suy nghĩ, code 3072 + 4096 suy nghĩ (`datamate/llm.py`: `STAGE_TOKENS`, `THINKING_TOKENS`). Worst-case đo được ≤ 27.3k token/request < `max_model_len` 32768; KV cố định nên không tăng VRAM.

Đo thật ở run025723: footprint 9B 25.62 GiB, 4B 10.12 GiB; mỗi model < 30 GiB, nên vừa card 32GB của máy chấm.


## Kiểm chứng trên CPU (source chốt 2026-11-03, trước khi chạy A100)

Đo trên đúng source sẽ upload; `source_changed_during_validation = False` ở cả train và public. Log: [fix_tests.log](../../validation/fix_tests.log), [fix_metrics_console.log](../../validation/fix_metrics_console.log), [fix_mock_console.log](../../validation/fix_mock_console.log); chi tiết ở [metrics_train.json](../../validation/metrics_train.json), [metrics_public.json](../../validation/metrics_public.json).

| Kiểm tra | Kết quả |
|---|---|
| Unittest | 91/91 đạt |
| Metric nhóm 1 trên train (3000 câu, rulebook train) | parse 1975/2009 (coverage 98.31%), đúng 1970/1975 (**99.75%**); `T2_ACCEPTANCE True` |
| Mọi category đi đường nhanh trên train | parse 2410/3000, đúng 2398 (99.50%); general 331/336, pharmacy 82/84, staff 14/14 |
| Public (1000 câu, không đọc gold) | nhóm 1 parse 550/606 (90.76%), có kết quả metric 492; mọi category parse 753; 30 + 14 business build views, 0 lỗi |
| Mock100 (`samples100`) | đủ 100 submission/log, 0 lỗi, 83 giây; path: fast 40, fast+code 13, code 47; 0 event plan/plan_verify |
| Đáp án đường nhanh trong mock100, chấm offline với gold | 53/53 đúng (trước khi sửa: 50/53) |
| Helper viết tay so với train | 33/33 ([train_helpers.json](../../validation/train_helpers.json)) |

**Cảnh báo về con số train.** Các sửa ngày 2026-11-03 dựa trên danh sách câu sai của train, nên 99.75% là ước lượng **lạc quan**, không phải holdout. Mock không kiểm được 9B/4B: MockLLM trả intent bằng chính parser luật nên luôn "agreement". Thước đo thật là run A100 và public leaderboard.

### Các sửa ngày 2026-11-03 (sau khi Codex bàn giao T1–T3)

Không có luật theo business_id/question_id. Hướng ưu tiên: không chắc thì trả `None` để đi đường sinh code, thay vì đoán.

- **Thận trọng hơn (fallback):** công nợ/"còn thiếu", tồn cuối/trong kho, nhập hàng/nhà cung cấp/"nhập trừ bán", "mặt hàng vẫn đang bán mà không bán ra", lý do huỷ, khách theo địa chỉ "ở đường"; câu có/không không ánh xạ được sang boolean; nhắc nhân viên mà không khớp được; so sánh Tết không rõ mốc; xu hướng giảm (metric trend chỉ kiểm tăng).
- **Ngôn ngữ:** alias telex (`trc`, `trawm`, `nhaats`, `nhaapj`, `mawtj hangf`, `tuwf`, `leen`…); phủ định "hok/k/hông/ko kê đơn"; "tiền tươi" = tiền mặt; "mấy phần trăm" không còn bị hiểu là đơn vị `phan`; "từ tháng A đến tháng B" bung đủ các tháng cho list/trend/tháng cao nhất; "Xu hướng … có phải … cao hơn" → trend boolean; "≥ N đơn hàng khác nhau" / "sp xuất hiện" → products_over.
- **Lớp ngữ nghĩa** (`semantic.py`, BUILD hash đổi nên cache view tự build lại): kênh `store/shop/pos/trực tiếp` = tại quầy, `zalo_oa` = zalo; thêm cột kênh `Nguồn đơn`/`Loại bán`; nhóm khách lấy cột `Hạng` trong bảng khách khi cột nhóm chỉ có ≤ 1 giá trị; danh mục nhân viên mã → tên (`views.staff_names`) để khớp câu hỏi theo tên.
- 12 câu train còn sai đều lệch số nhỏ do chi tiết nghiệp vụ (ví dụ size L 2519 so với 2535, tỉ lệ huỷ "tháng này"). Cố ý chưa vá từng câu để tránh overfit.

## Việc còn lại

| Việc | Trạng thái |
|---|---|
| T1 bỏ plan, siết verifier | ✅ |
| T2 lớp ngữ nghĩa + metric nhóm 1 | ✅ |
| T3 intent 9B + đường nhanh | ✅ đo thật run075509: PA 0.51 |
| T4 chạy 100 câu trên A100 40GB | ✅ run075509: 52/1/47, PA 0.51, 1286 giây ([phân tích](../../analysis/qwen100_20261103_075509_622101.md)) |
| T5 metric nhóm 2 | Chưa làm; xếp sau P2/P3 vì public ít câu loại này hơn train |
| T6 Docker, 2 × 32GB | **Hoãn** trong giai đoạn public test |

### Việc tiếp theo (cập nhật 2026-11-03 chiều)

Quyết định của người dùng: tạm thời không sửa dựa trên tập public; chỉ dùng 9B + 4B; thinking chỉ ở code/verify; đường code tối đa 2 lần sinh code, verify 1 lần; thêm 9B `normalize`; **chạy model trên H200 dùng chung, code/data/kết quả giữ ở local, không để thông tin cuộc thi trên H200**.

Đã làm sau run075509 (CPU, **chưa chạy GPU**):
- 9B `normalize`, thinking chỉ ở code/verify, đường code 2 lần + verify 1 lần, tự giảm `max_tokens` khi vượt context. 101 unittest đạt; mock100 xong, 0 lỗi, 118 giây ([norm_mock_console.log](../../validation/norm_mock_console.log)). Mock normalize là phép đồng nhất nên chưa đo được lợi ích.
- H1 đã kiểm: **106/106 CPU tests đạt, 12.462 giây** (`validation/h1_tests_final.log`); mock100 đủ 100 submission/log, 0 lỗi, 70.047 giây (`results/h1_mock_release/run_status.json`). Cả hai script đạt `bash -n`; payload remote LF và không có từ nhận diện bị cấm. Thêm privacy aliases local, tắt request logs, process-group stop và watchdog PID host chạy local. H2 đang cài/tải weights, H3/H4 chưa chạy. API key/alias/watchdog đã có CPU test; chưa tuyên bố đạt GPU.

Thứ tự việc tiếp theo nằm trong [HANDOFF.md](../../HANDOFF.md):
1. **H1** kiểm tra local (unittest, `bash -n`, test cho `LLM_API_KEY`, script remote không chứa từ khoá cuộc thi).
2. **H2** `h200.sh setup`, xác minh không có file mới ngoài folder.
3. **H3** smoke test: 2 server, VRAM thêm khoảng 34 GiB, warmup có reasoning ở code/verify, dọn sạch sau `stop`.
4. **H4** chạy samples100 trên H200, viết phân tích, so với run075509 (PA 0.51).
5. **H5** theo kết quả H4: P1 (chuẩn hoá thực thể trong intent 9B, không trả đáp án nghi ngờ khi không có xác nhận), bỏ cổng category nếu normalize tốt, xem lại cổng verify, T5 metric nhóm 2. Tạm hoãn các sửa dựa trên public (dev_009/010/012/013, luật tiếng lóng từ câu public).

`results/` bị Git ignore; gửi riêng `debug_bundle.zip` khi chuyển máy/agent.

## Giới hạn và bảo mật mới (2026-11-03)

Người dùng cho phép prompt thật vào RAM/GPU H200 qua SSH, không upload file dữ liệu/source dự án, không gửi tên nhận diện, không lưu prompt ở remote. Alias được thay trước HTTP và khôi phục output ở local; không ẩn dữ liệu khỏi quản trị viên host. `ALLOW_REMOTE_INPUT=1` chỉ là cổng thao tác, sự cho phép trong phiên này đã được ghi nhận. Giới hạn mặc định đổi từ 30.5 sang 30 GiB, KV vẫn 6/1.5 GiB. Chưa có số đo mới, không bảo đảm không OOM trước H3. Không sửa dựa trên public.

### H200: lỗi môi trường đã xác định

Setup model/venv: 36 GB, hai revision đúng, 199 package compatible. Smoke chưa qua: Triton không tìm thấy C compiler (`results/h200_smoke_retry_20261103/server_logs/coder.log`). Đã dừng/dọn service sau lỗi; chưa có prompt thật. Đang bổ sung compiler C/C++ portable bằng micromamba/conda-forge trong `tools/compiler` của folder service; không cài apt hay sửa hệ thống. Log: `validation/h200_compiler_setup.log`. Chưa có số đo VRAM hoặc PA mới.

## Cập nhật kiểm chứng H200 (2026-11-03, sau giới hạn thinking)

H1: 107/107 CPU tests đạt, 12.850 giây; mock100 trước đó đủ 100 rows/logs, 0 lỗi, 70.047 giây. H2: môi trường/compiler portable sẵn sàng, khoảng 37G; không sửa hệ thống bằng apt. H3: warmup 6 stage **đạt trong 60.719 giây**, tất cả finish_reason=stop; code 4095 và verify 2047 reasoning tokens. Lỗi trước đây là chỉ cộng max_tokens mà không gửi `thinking_token_budget`; hiện gửi native budget 4096/2048, tự giảm phần reasoning khi phải clamp context để chừa phần trả lời. Không tăng KV/VRAM. Giới hạn người dùng mới: 9B tối đa 30 GiB, 4B phân bổ hợp lý nhưng dưới 30 GiB; hiện KV vẫn 6/1.5 GiB, sẽ chỉ tăng 4B nếu số đo cho thấy cần.

H4 đang chạy ở `results/h200_train100_bounded_20261103`, chưa có PA cuối. Tunnel local 18000/18001 (8001 đang có tiến trình khác, không can thiệp). Chỉ dùng train; không sửa theo public. Prompt thật đã được người dùng cho phép vào RAM/GPU, thay tên nhạy cảm trước gửi; file dữ liệu/source/kết quả ở local. Bộ theo dõi VRAM ở local chỉ tính process family hai model, dừng nếu chạm 30 GiB. Receipt: `validation/h200_acceptance.json`. Sau run phải tắt/dọn service; không dừng tiến trình tenant khác.
