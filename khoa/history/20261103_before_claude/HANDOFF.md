> Bản lưu trước khi bàn giao Claude ngày 2026-11-03. Chỉ để tra lịch sử; đọc HANDOFF.md hiện hành ở thư mục khoa/ để tiếp tục.

# Bàn giao DataMate cho Codex

> **Run H200 mới nhất đã hoàn tất (2026-11-03): 100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](../../analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

## Việc tiếp theo sau run PA 0.60

1. Sửa đường exception có thể trả `final=None` và giữ lỗi gốc trong runner; có mock reproduction ở report, chưa xác nhận trigger thật của 6 câu.
2. Đồng bộ schema/prompt/validator của probe theo số cột từng operation (16/50 lượt hiện bị bác).
3. Nối/bind checked tools để model thực sự dùng khi đủ preconditions; run vừa rồi 0/92 execution có audit.

Không gán PA 0.60 cho tools; chưa có doanh nghiệp holdout độc lập. Đợt vừa rồi chỉ chạy/đánh giá, chưa sửa ba lỗi nêu trên. Giữ nguyên cấu hình GPU.

## Snapshot trước run: ba hướng đã triển khai, chờ đo model thật

Đã hoàn tất context có evidence khóa/grain/join, checked tools, và probe có giới hạn. Đọc [CONTEXT_TOOLS_PROBE.md](../../CONTEXT_TOOLS_PROBE.md) trước phần lịch sử bên dưới. Source: `datamate/data_context.py`, `verified_tools.py`, `probes.py`; tích hợp tại profiler/agent/sandbox/prompts/contracts/llm.

Nghiệm thu: **146/146 CPU tests**, 20,570 giây; **29 test mới** không dựa trên dataset thật. CLI synthetic100: 100 rows/logs, 0 lỗi, 20,781 giây. Cấu hình GPU giữ nguyên qua SHA-256 6 file. Artifact: `validation/context_tools_probe_*`; kết quả mock tại `results/context_tools_probe_synthetic100/`. Chưa đo chất lượng với model thật.

Việc tiếp theo là người dùng chạy Colab với source này rồi lấy debug bundle; không cần dựng GPU trên local. Khi phân tích, đo thêm: số câu gọi probe, checks requested/completed/unavailable, thời gian probe, tỷ lệ execution dùng từng tool, số contract failed và khả năng sửa được. Không coi audit rỗng là passed và không coi mock100 là điểm model. Giữ các ràng buộc không đọc gold trong inference, không luật theo ID/doanh nghiệp/public và không đổi GPU.

> Cập nhật sau run100 (2026-11-03): H200 có profile riêng **KV 11/8 GiB**, smoke peak **29.05/17.26 GiB**; Colab giữ nguyên GPU config. Đã thêm grounding entities/shift/calendar và policy đối chiếu thận trọng; **117/117 CPU tests đạt**. Chưa đo PA của bản logic mới; PA 0.48 là run trước các sửa này. Chi tiết nguyên nhân, thay đổi, giới hạn và kế hoạch tránh overfit: [IMPROVEMENT_PLAN.md](../../IMPROVEMENT_PLAN.md). Các snapshot cũ dưới đây giữ làm lịch sử.

> Trạng thái mới nhất 2026-11-03: **H1-H4 hoàn tất**. H200 train100: **66 đúng / 18 sai / 16 abstain, PA 0.48**, inference 1474.328 giây. Đỉnh VRAM 9B **24.23 GiB**, 4B **10.76 GiB**, trần mỗi model 30 GiB; đã dừng hai server, dọn remote và tunnel. **107/107 test CPU** đạt. Xem [phân tích đầy đủ](../../analysis/h200_train100_bounded_20261103.md) và [receipt](../../validation/h200_acceptance.json). Các mục ghi đang chạy/chưa kiểm bên dưới là nhật ký mốc cũ; bước tiếp theo là P1 và bảo vệ fast khi selector mâu thuẫn, chưa triển khai.

Cập nhật 2026-11-03 (chiều). Danh sách việc tiếp theo, theo thứ tự, kèm tiêu chí nghiệm thu. Phần "Đã xong" chỉ tóm tắt; chi tiết số liệu ở [STATUS.md](../../STATUS.md).

## Đọc theo thứ tự

1. [README gốc](../../../README.md): thể lệ, chấm điểm (đúng +1, sai −1, abstain 0). **Chỉ đọc.**
2. [AGENT_FLOW.md](../../AGENT_FLOW.md): flow hiện tại theo đúng source (normalize → đường nhanh → đường code 2 lần).
3. [STATUS.md](../../STATUS.md): kết quả các run, cấu hình, kiểm chứng CPU, việc còn lại.
4. [Phân tích run075509](../../analysis/qwen100_20261103_075509_622101.md): run GPU mới nhất (PA 0.51) và lý do các thay đổi sau đó.
5. [H200_SETUP.md](../../H200_SETUP.md): chạy model trên H200 dùng chung, **việc chính tiếp theo**.
6. [A10080_SETUP.md](../../A10080_SETUP.md): đường chạy Colab cũ (vẫn dùng được).

## Ràng buộc bắt buộc

- Code/artifact chỉ trong `khoa/`. **Không sửa** `README.md` ở root và `data_raw/`.
- Local là Windows, không có GPU. Model chạy trên H200 (xem [H200_SETUP.md](../../H200_SETUP.md)) hoặc Colab A100.
- **H200 là máy dùng chung.** Trên H200 chỉ được ghi vào `/home/coder/hoangnh279/viettle-sql-agent` (trong container `airace-code`). **Không được đưa lên H200 bất cứ thứ gì liên quan tới cuộc thi**: không code `khoa/`, không file data/câu hỏi/kết quả/tài liệu nhận diện. Người dùng cho phép prompt thật vào RAM/GPU qua SSH: thay tên nhạy cảm ở local, không lưu request ở remote, không upload file dữ liệu. Chạy xong phải tắt server và xoá log/tmp ngay.
- Hai model cố định: `Qwen/Qwen3.5-9B` (coder, port 8000) và `Qwen/Qwen3.5-4B` (verifier, port 8001), BF16. Không thêm model.
- Thinking **chỉ bật ở 9B `code` và 4B `verify`** (temperature 0.6, top_p 0.95, top_k 20, seed 0; vLLM `--reasoning-parser qwen3`). `normalize`, `intent`, `intent_verify`, `select` tắt thinking, temperature 0.
- Đường code: **tối đa 2 lần sinh code, 4B verify 1 lần** mỗi câu; lần 2 vẫn không có đáp án thì "không có kết quả" (abstain). Mỗi câu 300 giây.
- Cấu hình mới theo người dùng: H200 KV 9B 11 GiB / 4B 8 GiB, guard mỗi model <30 GiB; Colab giữ KV 6/1.5 GiB. Prefill 2048, workers/inflight/max_num_seqs 6, context 32768 giữ nguyên. Xem IMPROVEMENT_PLAN.md.
- Inference chỉ dùng câu hỏi, as_of_date, rulebook/calendar của split đang chạy và dữ liệu business. **Không đọc answers.jsonl, không logic theo business_id/question_id.** Gold chỉ dùng trong `tools/` và `evaluate.py`.
- **Tạm thời không sửa dựa trên tập public** (người dùng chốt 2026-11-03): không thêm luật/alias/ánh xạ rút ra từ câu hỏi hay dữ liệu public.
- Không reset/clean git; không commit/push trừ khi người dùng yêu cầu.

## Lệnh hữu ích (Git Bash, từ `D:\viettle-sql-agent`)

```bash
export PYTHONIOENCODING=utf-8 DATAMATE_CACHE=khoa/.cache_local
python -m unittest discover -s khoa/tests          # 101 test đạt lần đo cuối (trước khi thêm LLM_API_KEY)
python khoa/run.py --split_dir khoa/samples100 --data_dir data_raw/train/data --backend mock --out khoa/results/mock/submission.jsonl
python khoa/tools/validate_metrics.py --skip_public # metric tất định trên train (gold) + public (coverage)
khoa/remote/h200.sh setup | all | status | stop    # xem H200_SETUP.md
```

---

## Đã xong (tóm tắt)

| Việc | Kết quả |
|---|---|
| T1 bỏ plan/plan_verify | ✅ |
| T2 lớp ngữ nghĩa + metric nhóm 1 | ✅ train nhóm 1: 1970/1975 đúng (99.75%, lạc quan vì đã sửa dựa trên train) |
| T3 intent 9B + đường nhanh | ✅ |
| T4 chạy 100 câu A100 | ✅ run075509: **52/1/47, PA 0.51**, 1286 giây (run cũ 40/17/43, PA 0.23) |
| T6 Docker | Hoãn trong giai đoạn public test |
| Sau run075509 (CPU, **chưa chạy GPU**) | 9B `normalize`; thinking chỉ ở code/verify; đường code 2 lần + verify 1 lần; tự giảm `max_tokens` khi vượt context; `LLM_API_KEY`; script H200 (`khoa/remote/`) |

Phát hiện chính của run075509: đường nhanh đúng 52/53; đường code 47/47 abstain vì 4B trả `fix` 136/136 lần (bịa lỗi rulebook), trong khi 9B tự viết code chỉ đúng khoảng 50%.

---

## H1. Kiểm tra local sau các thay đổi cuối (làm trước)

H1 đã đạt 106/106 test CPU, mock100 đủ 100 rows/logs và 0 lỗi (70.047 giây); Bash syntax/LF/remote keyword check đạt. Log: `validation/h1_tests_final.log`, `validation/h1_mock_console.log`. Phần đã kiểm: thêm header `Authorization` từ biến môi trường `LLM_API_KEY` trong `datamate/llm.py` (`LocalLLM.session`), và hai script `khoa/remote/h200.sh`, `khoa/remote/remote_ops.sh`.

- `bash -n khoa/remote/h200.sh && bash -n khoa/remote/remote_ops.sh`; cả hai phải là LF (đã là LF lúc viết).
- Unittest toàn bộ phải đạt; thêm test: có `LLM_API_KEY` thì session gửi `Authorization: Bearer <key>`, không có thì không gửi.
- `grep -niE "zalo|zaic|datamate|cuộc thi|contest|competition" khoa/remote/remote_ops.sh` phải rỗng (script này được gửi lên H200 qua stdin).
- Mock100 chạy xong, 0 lỗi.

## H2. Dựng môi trường trên H200 (một lần)

Theo [H200_SETUP.md](../../H200_SETUP.md) §4. `khoa/remote/h200.sh setup` cài uv + Python 3.12 + vLLM 0.33.0 và tải weights đúng revision đã dùng trên Colab, tất cả trong folder.

Nghiệm thu:
- `h200.sh status` chạy được; `du -sh` folder khoảng 35–40 GB.
- **Không có file mới ngoài folder**: tạo marker trong folder trước khi setup, sau đó chạy `find / -xdev -newer <marker> -not -path '<folder>/*' -not -path '/proc/*' -type f` trong container; kết quả chỉ được có file hệ thống không do mình tạo. Có file của mình thì sửa biến môi trường trong `remote_ops.sh` rồi xoá file đó.
- Ghi số thật (thời gian cài, dung lượng, revision) vào H200_SETUP.md.

## H3. Smoke test trên H200

`h200.sh start` → `h200.sh tunnel` → warmup (đoạn đầu của `h200.sh run`, hoặc chạy `all` với `EXTRA_RUN_ARGS="--limit 3"`) → `h200.sh stop`.

Nghiệm thu:
- Hai server lên; log có dòng `GPU KV cache size` (kỳ vọng khoảng 176k token cho 9B, 44k cho 4B như A100).
- VRAM tăng thêm khoảng 34 GiB, không hơn (đo `nvidia-smi` trước/sau). Không có OOM, của mình hay của tenant khác.
- Warmup đạt; stage `code`/`verify` có `reasoning`, các stage khác không.
- Sau `stop`: không còn tiến trình từ `.venv` của folder; trong folder không còn `logs/`, `run/`, `tmp/`, `home/`.

## H4. Chạy samples100 trên H200 và phân tích

`khoa/remote/h200.sh all` (mặc định `SPLIT=khoa/samples100`, `DATA=data_raw/train/data`). Kết quả nằm ở `khoa/results/h200_<thời gian>/` trên máy local.

Viết `analysis/<run>.md` theo mẫu run075509 và so sánh với run075509 (PA 0.51), gồm:
- PA, đúng/sai/abstain theo `path`, theo category và theo kiểu đáp án;
- normalize: số câu có `intent_rules_source = normalized` và độ đúng của chúng, `normalize_error`;
- đường code: số lần sinh code, verdict của 4B (còn trả `fix` 100% không), câu `repaired` đúng/sai, `code_fallback`;
- `finish_reason = length` ở code/verify, `clamped_max_tokens`, số câu hết 300 giây, wall time;
- ảnh hưởng của GPU dùng chung (H200 đang 100% util do tenant khác), nên tốc độ không so 1:1 với A100.

Cập nhật STATUS.md bằng số thật.

## H5. Việc tiếp theo sau H4 (theo kết quả H4 mà chọn)

1. **P1 (nhỏ, không dựa trên public):** chuẩn hoá giá trị thực thể trong intent 9B theo view (tên nhân viên → mã…; giá trị không có trong view thì loại intent đó), vì đây là nguyên nhân câu sai duy nhất của run075509; không trả đáp án nghi ngờ (0/rỗng) khi không có xác nhận; so sánh intent bỏ qua trường không ảnh hưởng metric (`unit`/`rank_by` của câu doanh thu) để bớt `intent_verify`.
2. Nếu normalize tốt: bỏ cổng `category` theo từ khoá, để 9B quyết câu có thuộc metric nào.
3. Nếu 4B verify vẫn vô dụng khi có thinking: cân nhắc bỏ cổng verify ở đường code (mô phỏng run075509: chỉ +3 đến +5/47).
4. **T5 metric nhóm 2** (công nợ, hiệu ứng tăng giá, lợi nhuận, nhập hàng, tồn kho…): thêm vào `metrics.py` + `intent_rules.py`, kiểm chứng bằng `tools/validate_metrics.py` trên train ≥ 95%.
5. **Tạm hoãn** (dựa trên public): sửa lớp ngữ nghĩa cho dev_009/010/012/013, thêm luật tiếng lóng lấy từ câu public.

---

## Prompt gợi ý cho Codex

> Đọc khoa/HANDOFF.md, H200_SETUP.md, AGENT_FLOW.md, STATUS.md và analysis/qwen100_20261103_075509_622101.md, rồi xem source liên quan (`datamate/agent.py`, `llm.py`, `prompts.py`, `contracts.py`, `khoa/remote/*.sh`). Làm lần lượt H1 → H4 trong HANDOFF.md; mỗi bước phải đạt tiêu chí nghiệm thu và ghi số thật vào STATUS.md / H200_SETUP.md. Trên H200 chỉ ghi trong `/home/coder/hoangnh279/viettle-sql-agent`, không đưa lên đó bất cứ thứ gì liên quan tới cuộc thi, chạy xong phải tắt server và dọn ngay. Không sửa data_raw/ hay README root, không đọc gold trong inference, không logic theo business_id/question_id, không sửa dựa trên tập public, không đổi cấu hình GPU đã chốt.

## Tiếp tục H2–H4 (cập nhật trong phiên 2026-11-03)

H2 setup đang tải weights, log local `validation/h200_setup.log`. H3/H4 chưa chạy. Người dùng đã cho phép prompt thật vào RAM/GPU H200 theo điều kiện bảo mật nêu trên; không hỏi lại. `smoke` chỉ dùng dữ liệu giả; `ALLOW_REMOTE_INPUT=1 h200.sh all` mới chạy samples100. Watchdog chạy local, nhận PID host qua SSH để đo đúng VRAM trong container. Giới hạn mặc định mới 30 GiB, giữ KV 6/1.5 GiB và các tham số batching/context. Chỉ ghi kết quả H2/H3/H4 khi có số đo; chưa xác minh đầy đủ không có file ghi ngoài folder.

## Cập nhật kiểm chứng H200 (2026-11-03, sau giới hạn thinking)

H1: 107/107 CPU tests đạt, 12.850 giây; mock100 trước đó đủ 100 rows/logs, 0 lỗi, 70.047 giây. H2: môi trường/compiler portable sẵn sàng, khoảng 37G; không sửa hệ thống bằng apt. H3: warmup 6 stage **đạt trong 60.719 giây**, tất cả finish_reason=stop; code 4095 và verify 2047 reasoning tokens. Lỗi trước đây là chỉ cộng max_tokens mà không gửi `thinking_token_budget`; hiện gửi native budget 4096/2048, tự giảm phần reasoning khi phải clamp context để chừa phần trả lời. Không tăng KV/VRAM. Giới hạn người dùng mới: 9B tối đa 30 GiB, 4B phân bổ hợp lý nhưng dưới 30 GiB; hiện KV vẫn 6/1.5 GiB, sẽ chỉ tăng 4B nếu số đo cho thấy cần.

H4 đang chạy ở `results/h200_train100_bounded_20261103`, chưa có PA cuối. Tunnel local 18000/18001 (8001 đang có tiến trình khác, không can thiệp). Chỉ dùng train; không sửa theo public. Prompt thật đã được người dùng cho phép vào RAM/GPU, thay tên nhạy cảm trước gửi; file dữ liệu/source/kết quả ở local. Bộ theo dõi VRAM ở local chỉ tính process family hai model, dừng nếu chạm 30 GiB. Receipt: `validation/h200_acceptance.json`. Sau run phải tắt/dọn service; không dừng tiến trình tenant khác.
