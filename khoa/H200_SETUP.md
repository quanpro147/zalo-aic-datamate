# Hai model trên H200 dùng chung

> **2026-11-04: quyền truy cập H200 đã bị thu hồi — không còn GPU để chạy.** Mọi lệnh `khoa/remote/h200.sh` hiện không dùng được. Không còn run nào có thể fetch.
>
> **Public test chưa có kết quả.** Ngày 2026-11-03 18:26 UTC đã launch job detached `public-launch` (1000 câu / 14 doanh nghiệp, cấu hình hiện hành KV 11/8 GiB, 6 workers, time_budget 300). Lần kiểm tra cuối: warmup passed, **37/1000** predictions, không lỗi. Kết quả **chưa được `public-fetch` về local** trước khi mất quyền, nên coi như mất. Code + `data_raw/public_test` đã được upload vào `/home/coder/hoangnh279/viettle-sql-agent/job/` (ngoại lệ người dùng cho phép một lần); job tự xoá code/data khi kết thúc, nhưng nếu bị dừng giữa chừng do thu hồi thì **không xác nhận được đã xoá**. Kết quả/tiến độ cuối cùng không kiểm chứng được.
>
> Chế độ detached (giữ lại để dùng trên máy GPU khác có shell lâu dài): [remote/public_job.sh](remote/public_job.sh) chạy server + runner trong cùng container (bind 127.0.0.1, key sinh tại remote), trap EXIT dừng server, xoá code/data/cache, chỉ giữ `job/out/`. Lệnh: `ALLOW_REMOTE_INPUT=1 ALLOW_REMOTE_CODE=1 h200.sh public-launch`, `public-status`, `public-fetch` (tải về rồi xoá `job/`; `FORCE=1` để lấy dở dang không xoá), `public-kill`, `public-clean`. Runner dùng venv CPU riêng `$W/runner` (pandas 2.2.1, numpy 1.26.4, duckdb 1.5.6, openpyxl 3.1.2, requests 2.32.3, python-calamine) cài bằng `remote_ops.sh setup-runner`. Không có guard VRAM khi detached (chỉ log `gpu_memory.log` 30 giây/lần). Job lỗi giữa chừng không resume tại chỗ được vì code đã xoá; phải fetch rồi launch lại với `RUN_ARGS=--resume`. Mock 20 câu public local đã chạy qua để kiểm đường dẫn split/data; job thật chưa từng chạy hết.

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

> **Run H200 mới nhất (2026-11-03 tối, sau P0/P1): `results/h200_p0_p1_20261103/`, 71 đúng / 6 sai / 23 abstain, PA 0.65**, inference 832.844 giây, peak 29.14/17.26 GiB, 0 lỗi runner; warmup giờ có stage probe (8 call). Cleanup xác nhận stopped, GPU 0 MiB, key xóa. [Phân tích](analysis/h200_p0_p1_20261103.md).
>
> Run trước đó: **100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

Cập nhật 2026-11-03. Service/model/compiler chung trên remote; code, dữ liệu, output và phân tích ở local. Source cải thiện và giới hạn đánh giá: [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md).

## Cấu hình hiện hành, tách khỏi Colab

| | 9B coder | 4B verifier |
|---|---:|---:|
| Checkpoint | Qwen/Qwen3.5-9B | Qwen/Qwen3.5-4B |
| KV H200 | 11 GiB | 8 GiB |
| Native thinking cap code/verify | 4096 | 2048 |
| Max tokens tổng code/verify | 7168 | 2432 |
| VRAM peak smoke đo thật | 29.046875 GiB | 17.255859375 GiB |
| KV token capacity | 310303 | 225900 |

BF16; context 32768, prefill 2048, sequences/server 6, workers/inflight 6. Capacity không phải số request chạy thực: giới hạn vẫn 6. Guard ở local dừng nếu một model chạm 30 GiB hoặc không đo được PID. Đây là guard lấy mẫu, không phải phân vùng VRAM cứng. Extra KV coder phục vụ prefix cache; verifier đủ sáu full context và thêm prefix. Không tự lấp đầy VRAM 4B đến 30 GiB.

**Colab A100 giữ nguyên GPU config**, KV 6/1.5 GiB và các tham số worker/context/prefill cũ. Chỉ remote/remote_ops.sh đổi ngân sách H200. Hash kiểm chứng ở validation/colab_before_h200_tuning.json và generalization_acceptance.json. Các sửa logic grounding/router áp dụng chung hai môi trường.

## Địa chỉ và phạm vi

- SSH alias local: h200, dùng key có sẵn trong SSH config; container airace-code, user coder.
- Folder duy nhất được phép ghi trên remote: /home/coder/hoangnh279/viettle-sql-agent. Không ghi code/dataset/report dự án vào đó.
- Service trong container nghe private bridge 8000/8001, có bearer key theo phiên. Tunnel local mặc định **18000/18001**, tránh service khác đang dùng 8001. Có thể đổi H200_LOCAL_CODER_PORT/H200_LOCAL_VERIFIER_PORT.
- Remote RAM/GPU xử lý prompt thật đã được người dùng cho phép. LLM_REDACT_IDENTIFIERS=1 thay tên nhạy cảm trước HTTP và khôi phục output tại local; không upload source/data file. Tắt request logging, core dumps và usage telemetry. Alias không ngăn quản trị viên host đọc RAM/GPU; không coi đây là môi trường riêng tư.
- Không dùng start_servers.py trên remote. Chỉ stream remote_ops.sh chung qua stdin, không chuyển cả folder khoa/. memory_watch.py chạy ở local, dùng host PID từ docker top và số đo GPU để tránh nhầm PID trong container.

## Môi trường đã cài

Folder khoảng 37G, gồm bin/uv, Python, .venv, models, tools/compiler và compile caches. Không cài apt hoặc sửa môi trường hệ thống.

- Python 3.12.16, vLLM 0.33.0, torch 2.14.0+cu130, CUDA 13.0; check 199 package compatible.
- Compiler portable conda-forge GCC 15.3.0 qua micromamba, nằm tools/compiler. CC/CXX trỏ đúng binary; libc/sysroot của compiler ở cùng folder. Container ban đầu không có C compiler, khiến Triton fail; đã sửa.
- Coder revision c202236235762e1c871ad0ccb60c8ee5ba337b9a.
- Verifier revision 851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a.
- H200 dùng chung, không được dừng tenant khác. Driver và lượng tài nguyên rảnh có thể đổi; không lấy wall time so trực tiếp với A100 riêng.

## Chạy từ local bằng Git Bash

```bash
khoa/remote/h200.sh setup     # dùng lại venv/weights/compiler đã có
khoa/remote/h200.sh check     # compiler, dependency check, versions, revisions
khoa/remote/h200.sh smoke     # dữ liệu giả: start/tunnel/warmup/fetch/stop
ALLOW_REMOTE_INPUT=1 khoa/remote/h200.sh all khoa/results/new_run
khoa/remote/h200.sh stop
```

all chạy warmup trước, chỉ chạy dataset khi warmup pass; có trap fetch logs và stop/clean khi thành công hoặc lỗi. Đừng sửa h200.sh trong khi một Bash process đang đọc script đó. Không gọi start lần nữa khi đã có session; xem status/stop trước.

Nếu giữ server để chẩn đoán, dùng start rồi tunnel, sau đó run với ALLOW_REMOTE_INPUT=1; **phải bao bằng trap hoặc tự stop cuối cùng**. Tự gọi start không tạo một run tự dừng. run ghi output local, evaluate gold chỉ sau inference nếu split có answers; gold không đưa vào model. Mặc định samples100/train; không sửa dựa public.

stop đóng tunnel, dừng process group của hai server và Python thuộc đúng venv, dọn logs/run/tmp/home/config/share. Giữ models/.venv/python/tools và compile caches để lần sau dùng lại. API key ở remote/.state bị gitignore và xóa sau stop; không đưa key vào report/bundle.

## Kiểm chứng đã có

- Run thật mới nhất: `results/h200_context_tools_probe100_20261103/`, **69 đúng / 9 sai / 22 abstain, PA 0.60**, 1408.891 giây inference, 1716.735 giây toàn workflow. Peak **29.185546875/17.255859375 GiB**. Hai server đã dừng, key xóa, cleanup xác nhận. Có 6 lỗi runner; không phải run hoàn toàn không lỗi.
- Probe 34/50 completed, 16 lỗi contract số cột; **0/92 execution gọi checked tools**. Không quy mức tăng PA cho tools. [Phân tích](analysis/h200_context_tools_probe100_20261103.md), [receipt](validation/h200_context_tools_probe100_acceptance.json).
- Source hiện tại: **146/146 CPU tests**, 20.570 giây. CLI synthetic100: 100 rows/logs, 0 lỗi, 20.781 giây; không phải điểm model. CPU fixtures có rename/reorder/entities/calendar perturbations, không chứng minh holdout accuracy.
- Smoke KV11/8 trước run: passed, `results/h200_kv11_8_smoke/`, peak 29.046875/17.255859375 GiB. Số peak đầu file là smoke, số ở bullet run là workload thật mới nhất.
- Run cũ KV6/1.5 trước grounding/router: 66/18/16, PA 0.48, 1474.328 giây; chỉ để đối chiếu. Không có holdout doanh nghiệp sạch.
- Kế hoạch **P0–P4 chưa triển khai**: [HANDOFF.md](HANDOFF.md), [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md). Không khởi động GPU cho phiên chỉ sửa tài liệu; sau sửa source phải CPU/mock đạt trước khi tới full100 regression mới.

## Dữ liệu chẩn đoán

Receipt run mới: validation/h200_context_tools_probe100_acceptance.json; CPU log: validation/context_tools_probe_tests.log. Receipt grounding/router và run cũ vẫn giữ riêng làm lịch sử. Chi tiết artifacts trong HANDOFF.md. Mọi kết quả trong results/ là local-only và bị gitignore. Không upload debug bundle lên máy dùng chung: bundle có source, câu hỏi và reasoning.
