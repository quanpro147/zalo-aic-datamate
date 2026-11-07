# Trạng thái hiện hành

> **ĐỌC TRƯỚC NHẤT — 2026-11-06 (Claude): [HANDOFF_V10_TO_CODEX.md](HANDOFF_V10_TO_CODEX.md).** Tổng hợp mọi phép đo public (0.337 là file ghép), 4 bản sửa dữ liệu/intent giải thích toàn bộ lỗi revenue, 3 bản sửa routes, gói `drive_upload_v10_fix`, việc tiếp theo theo thứ tự. Các khối bên dưới là lịch sử.

> **ĐỌC TRƯỚC NHẤT — 2026-11-05 (Claude): [PLAN_V10_VOTE.md](PLAN_V10_VOTE.md).** Mốc public 0.337 (file ghép 2 run, không phải solution): đáp án pure-code không trùng một lần sinh code độc lập chỉ đúng 32%. Việc tiếp: code path v10 sinh K chương trình → chạy → bỏ phiếu (cờ `--code_vote`), hiệu chỉnh trên train, rồi public + Docker 2×5090. Các khối bên dưới là lịch sử.

> **Kết quả public v9 đã có — đọc [HANDOFF_V9_RESULTS_TO_CLAUDE.md](HANDOFF_V9_RESULTS_TO_CLAUDE.md) trước.** V9 gốc0.262; bỏ132 pure-code final fix-kept0.286; khôi phục48 lượt đầu0.270. Suy từ điểm tổng: nhóm48 có16 đúng/32 sai, nhóm84 có38 đúng/46 sai. Run G4 completed, 588/588 compute plan unavailable. Chưa đổi inference policy; các banner “chưa có điểm” và kỳ vọng bên dưới là lịch sử.

> **ĐỌC TRƯỚC — trạng thái 2026-11-05 (Claude): [PLAN_V8_PUBLIC.md](PLAN_V8_PUBLIC.md).** Source hiện hành = v8 + M1 + zero_guard (mặc định CLI), chưa có điểm public. Mốc portal tốt nhất 0.308 (biến thể của public run cũ). M0b dev: 75/10/15 PA 0.65. Việc tiếp: chạy public1000 bằng `colab_g4.ipynb` (package `drive_upload_public_v9/khoa`), nộp 3 file, quyết định theo mục 6, rồi T1–T6 (phân tích, áp quyết định, sửa rẻ code path, Docker 2×5090, dữ liệu + fine-tune verifier). Số liệu M0/M0b: [M0_COLAB.md](M0_COLAB.md). 250/250 CPU tests, chưa commit. Các khối bên dưới là lịch sử.

> **Diagnostic mới để chạy Colab:** `samples100_v2` có 100 câu/30 doanh nghiệp, overlap với `samples100` = 0, hash questions `6bb61e2c...a8bbc6`. Dùng notebook `colab_sample100_v2.ipynb` và package `drive_upload_sample100_v2/khoa`; package tự chứa dữ liệu bảng. Inference không đọc gold, evaluator chạy sau inference. Xem [SAMPLE100_V2_COLAB.md](SAMPLE100_V2_COLAB.md).

> **Mới nhất — planning assets 2026-11-04:** `business-manifest/1` được phân tích/cache một lần mỗi doanh nghiệp; `compute-plan/1` thay debt binder trong answer path; verifier 4B kiểm từng plan claim bằng `T/E/H/L` evidence IDs; registry `verified-primitives/1` có bốn primitive nhỏ ghép được và bốn primitive cấu trúc/nghiệp vụ. Acceptance cuối **223/223 tests**, synthetic mock100 **100/100 logs, 0 lỗi**. Chưa có GPU/model PA mới. Đọc [PLANNING_ASSETS.md](PLANNING_ASSETS.md) và receipt `validation/planning_assets_20261104_v4_acceptance.json`. GPU profile/model/budget không đổi.

> **Mới nhất — sửa sau public PA0.286 (2026-11-04):** xem [GENERALIZATION_RELEASE.md](GENERALIZATION_RELEASE.md) và CPU receipt `validation/generalization_20261104_v2_acceptance.json`. Source có fast representational guards/unsupported, targeted selector issues, parse nhiều tháng/năm/thứ tự, mapping-unknown fallback, runtime/date compatibility, code đầu non-thinking/repair reasoning và verify lại repair. **Chưa đo model/GPU/PA của source mới.** Các mốc197 tests/H200/public chưa chạy phía dưới là lịch sử; kết quả public đã có trong [báo cáo](analysis/public1000_20261104_043027_524594.md). Không sử dụng PA0.72 của train100 để khẳng định private/public accuracy.

Mốc 217 tests/`drive_upload_v3` dưới đây là release trước. Package Colab hiện hành sau planning assets là `drive_upload_v7/khoa`; phải tạo run mới, không resume source cũ.

> **NEXT_FIXES 1–3 đã vào source trước public1000:** sandbox shim/static checks, safe code extraction và debt reference IDs. **197/197 tests**, mock100 0 lỗi. Replay không gold: 14 namespace errors → 0 runtime import/name residual; 14/99 execution bị static block và 0 block trên execution cũ từng có answer; 8 SyntaxError cũ → 3 parseable + 5 rejected. Debt ID mới chỉ đạt synthetic, chưa đo model. Verifier/sampling/GPU giữ nguyên. [Phân tích](analysis/next_fixes_cpu_20261104.md), [receipt](validation/next_fixes_acceptance.json).

> **Colab public1000 đã setup, chưa chạy GPU:** H200 không còn dùng. `colab_run.ipynb` chạy đúng `data_raw/public_test` trên A100 40 GB, resume từ working JSONL, không đọc gold/evaluate, chỉ phát hành `SUBMIT_PUBLIC/submission.jsonl` sau khi đủ 1000 ID hợp lệ và tự cleanup/unassign. GPU profile không đổi; Agent giờ gồm NEXT_FIXES 1–3 ở trên. Mock runner/finalizer đủ 1000 ID, missing/extra 0; mock không đo chất lượng. Hướng dẫn: [PUBLIC_EVAL_COLAB.md](PUBLIC_EVAL_COLAB.md).

> **Cập nhật cuối của Claude (2026-11-04) — đọc trước tiên:**
> - **H200 đã bị thu hồi.** Không còn GPU; mọi số đo phía dưới là lịch sử. Mục GPU nào cần chạy phải tìm máy khác (Colab A100: [A10080_SETUP.md](A10080_SETUP.md)) hoặc dừng ở CPU/mock.
> - **Public test (1000 câu) chưa có kết quả**: job detached đã chạy tới 37/1000 rồi mất quyền trước khi fetch. Chi tiết và cách chạy detached: [H200_SETUP.md](H200_SETUP.md).
> - **Việc sửa tiếp theo, đã phân tích trên log run 100 câu mới nhất (75/3/22, PA 0.72): [NEXT_FIXES.md](NEXT_FIXES.md).** Toàn bộ điểm mất ở code path (fast path 54/54 đúng). Thứ tự: (1) shim sandbox cho `helpers`/`tables`/`tools`/tên bảng + kiểm tĩnh AST, ~13/41 lỗi execution; (2) `code_response` không chạy văn xuôi khi thinking cạn budget, thử `presence_penalty`, ~6 SyntaxError; (3) debt binder trích dẫn bằng ID thay chép nguyên văn (0/6 dispatch, so với markdown thô là nguyên nhân chính); (4) **giữ** chính sách verify→repair: tính trên điểm cuối nó net +18 so với +9 khi bỏ verifier và +7 khi `fix`→abstain — trái với kết luận "4B kém đi" của báo cáo verifier-context; (5) đo tất định bằng hai run cùng source.
> - Không có thay đổi source `datamate/` nào sau run verifier-context; chỉ thêm `remote/public_job.sh`, lệnh `public-*` trong `remote/h200.sh`, `setup-runner`/`job-*` trong `remote/remote_ops.sh`. Chưa commit.

> **Run verifier-context H200 2026-11-04: 75 đúng / 3 sai / 22 abstain, PA 0.72**, đủ 100 câu, 0 lỗi. So mốc 77/7/16 PA0.70: sai giảm nhưng abstain tăng. 4B **không cải thiện phân biệt tổng thể**: `ok` precision 80%, false-fix 69.231% (mốc 46.875%), fix recall 85.714%. Inference 1059.422 giây; peak 9B/4B 29.1426/17.3438 GiB; server stopped, key xóa. [Phân tích](analysis/h200_verifier_context100_20261104.md), [receipt](validation/h200_verifier_context100_acceptance.json).

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Cập nhật 2026-11-03 tối. **P0/P1 đã kiểm trên H200**. Registry 4 tools và P2 debt-only dispatch đã đạt CPU/mock; chưa chạy model thật. Binding tồn kho/giao hàng, verifier V1/V2 và fine-tune chưa làm. Đọc [HANDOFF.md](HANDOFF.md) để bắt đầu, [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md) để thực hiện và [AGENT_FLOW.md](AGENT_FLOW.md) để hiểu flow.

## Run model thật mới nhất — registry + debt binding

`results/h200_debt_binding100_20261103/`, cùng 100 câu/30 doanh nghiệp, input hash khớp, source snapshot không đổi. **77/7/16, PA 0.70**, 800.469 giây inference, 1086.953 giây cả workflow. So run P0/P1: +6 đúng, +1 sai, -7 abstain; không quy kết nhân quả vì khác source/candidate/sampling.

Binding công nợ: **6 calls, 3 declined, 3 invalid (2 lỗi quote/cột, 1 bị cắt), 0 dispatched**. Cả 6 công nợ vẫn abstain. Library/CPU plumbing đạt nhưng mục tiêu model thật dùng debt tool **chưa đạt**, cần thiết kế lại grounding/bằng chứng/phân loại debt semantics trước khi sửa tiếp. Verifier policy không đổi; không fine-tune.

Probe 56/56 completed, 149/149 checks. Code89 + bind6, verify48; 0 runner/infra errors. Peak **29.142578125/17.328125 GiB**, hai server stopped, key xóa. Preflight **178/178 CPU tests**, 32.527 giây (thêm test bind warmup); BIND_SCHEMA smoke thực đạt.

7 sai: delivery3, slow_mover2, inventory1, price_effect1. Ba delivery đã chứng minh đếm row sai grain; distinct order+round khớp gold. Chi tiết và phạm vi chưa xác định ở [analysis](analysis/h200_debt_binding100_20261103.md). Các audit/debug bundle giữ local; không có sửa source sau khi xem kết quả.

## Run trước — P0/P1


`results/h200_p0_p1_20261103/`, cùng 100 câu / 30 doanh nghiệp (hash khớp) với hai run H200 trước.

| Chỉ số | Run trước (trước P0/P1) | **Run này (sau P0/P1)** |
|---|---:|---:|
| Đúng / sai / abstain | 69 / 9 / 22 | **71 / 6 / 23** |
| PA | 0.60 | **0.65** |
| Wall inference (gồm load trong runner) | 1408.891 giây | **832.844 giây** |
| VRAM peak 9B / 4B | 29.19 / 17.26 GiB | **29.14 / 17.26 GiB** |
| Lỗi runner / infrastructure | 6 / 0 | **0 / 0** |
| Probe completed / unavailable / không dùng | 34 / 16 / 50 | **53 / 3 / 44** |
| Checked-tool executions / executions | 0 / 92 | **1 / 103** (failed: kwarg bịa) |

Không quy cả +0.05 PA cho P0/P1: 23 câu đổi outcome giữa hai run (có 5 correct→abstain, 2 correct→wrong) do sampling thinking ở code/verify. Wall time giảm chủ yếu vì lần này H200 không có tenant khác. Cleanup xác nhận coder/verifier stopped, GPU 0 MiB, key phiên xóa; source hash không đổi trong lúc chạy.

[Phân tích](analysis/h200_p0_p1_20261103.md); [receipt](validation/h200_p0_p1_acceptance.json). Run trước: [phân tích](analysis/h200_context_tools_probe100_20261103.md). Logs/debug_bundle giữ local.

## Flow và source đã có

- Loader CSV/Excel/SQLite, cleaning/cache; semantic views có audit; rulebook/calendar runtime.
- Fast path: normalize → rules intent + 9B intent → grounding → nếu lệch thì 4B chọn intent → metric; câu hard/0/rỗng được code đối chiếu theo policy bảo vệ fast.
- Code path: structural context khóa/grain/join → một lượt probe có whitelist → tối đa 2 lần code + một verify, trong 300 giây.
- `data_context.py` đo full-row keys/joins có giới hạn breadth; grain vẫn là giả thuyết cấu trúc.
- `verified_tools.py` đã có merge/debt/lot_balance/count_events và audit; sandbox chặn answer khi contract fail. **Run model gần nhất có 1/103 execution gọi tools, nhưng failed; dispatch mới chưa đo GPU**; audit rỗng không được gọi là passed.
- Client có thinking cap thật cho code/verify, strict JSON contracts, clamp output khi vượt context, bearer auth, remote alias; runner có fsync/resume và stop khi model chết.
- **P0:** `Agent.solve` luôn trả prediction hợp lệ (lỗi → abstain + `error/error_phase/error_stage/traceback`); runner tách lỗi `business_init` với lỗi từng câu, sentinel `STOP` riêng cho model service chết.
- **P1:** `probes.OPS` là nguồn chung cho wire schema (`anyOf` theo op, join tách theo số khóa), validator và câu chữ prompt. Warmup có stage probe để kiểm server nhận schema.

- **Gọi tool (sau run P0/P1, chưa chạy GPU):** trước khi thực thi, code sinh ra được phân tích AST; mọi lời gọi `tools.*` sai chữ ký (tham số bịa, thiếu, policy ngoài miền) được báo **cùng lúc** kèm chữ ký đúng và gợi ý lọc DataFrame trước, không tốn sandbox. Tool nhận khóa là chuỗi hoặc list (trước đây chuỗi bị tách thành ký tự), `rule` bỏ ngoặc bọc và so khớp không phân biệt khoảng trắng. Prompt có một ví dụ gọi `tools.debt` tổng hợp. Kiểm trên 195 code thật của hai run: chỉ bắt đúng 1 lời gọi sai, 0 báo nhầm. Không tự bỏ tham số sai, vì làm vậy sẽ mất điều kiện lọc.
- **Verifier 4B:** phân biệt đúng/sai có tín hiệu, nhưng chính sách nhận bản sửa không verify lại làm mất tác dụng. [Phân tích](analysis/verifier_4b_20261103.md).

## Việc chưa hoàn thành

| P | Quan sát | Công việc tiếp | Trạng thái |
|---|---|---|---|
| P0 | Run mới 0 lỗi runner; test mock lỗi context/code/execution/review/validation/init | — | **Xong** (trigger gốc 6 lỗi cũ vẫn chưa xác nhận) |
| P1 | Run mới 0 lỗi số cột; 3 unavailable còn lại do tên sai (2) và bị cắt (1) | — | **Xong** |
| P2 | Registry + debt binding/dispatch + audit đã đạt CPU/mock | Đo debt dispatch model thật; tồn kho/giao hàng binding chưa triển khai | Debt CPU xong, full P2 còn dở |
| P3 | Debt 0/0/6; inventory 3/0/4; delivery 1/2/1; profit 1/2/1 | Bất biến ledger và lot theo runtime rules | Chưa sửa |
| P4 | Đã có một regression sau P0/P1 | Lặp lại sau P2/P3 | Đang dở |

Model ở run cũ gần như không dùng tools; source mới đã dispatch debt bằng local binder khi đủ điều kiện nhưng chưa đo GPU. Không gán PA tăng cho tools. Candidate repaired vẫn có thể nhận mà không verify lại; rủi ro này chưa sửa. **Rủi ro tất định:** luật thi cho phép lệch PA ≤ 0.03 giữa lần nộp và lần BTC chạy lại; hai run có 23 outcome thay đổi nhưng source đã khác (agent/probes/prompts/runner), nên chưa đo được phương sai cùng source. Cần benchmark lặp với source/input/config đóng băng; không quy toàn bộ thay đổi cho sampling.

## Kiểm chứng CPU gần nhất

- **177/177 unittest đạt**, 33.257 giây sau registry/debt dispatch/offline scorer (thêm 20 test). Log: [debt_binding_tests.log](validation/debt_binding_tests.log). Mốc trước: **157/157** sau sửa gọi tool (153 + 4 test chữ ký/khóa/rule/agent không chạy lời gọi sai). Log: [tool_calls_tests.log](validation/tool_calls_tests.log). Mốc P0/P1: 153/153, [p0_p1_tests.log](validation/p0_p1_tests.log).
- CLI mock100 hoàn toàn tự tạo: **100 rows / 100 logs / 0 lỗi**, 22.094 giây. [Receipt](validation/p0_p1_synthetic100_mock100.json); kết quả `results/p0_p1_synthetic100/`. Mock không đo PA.

## Cấu hình đã chốt

| Tham số | H200 dùng chung | Colab / máy chấm |
|---|---:|---:|
| Checkpoints | Qwen3.5-9B + Qwen3.5-4B BF16 | Như trái |
| KV 9B / 4B | **11 / 8 GiB** | **6 / 1.5 GiB** |
| Trần từng model | **<30 GiB** | **<30 GiB** |
| Workers / inflight / sequences | **6 / 6 / 6** | Như trái |
| Context / prefill | **32768 / 2048** | Như trái |
| Code / verify mỗi câu | **2 / tối đa 1** | Như trái |
| Deadline mỗi câu | **300 giây** | Như trái |

Probe 1 request/3 checks/512 output token/5 giây tổng local. Thinking chỉ code/verify; native caps 4096/2048, output tổng 7168/2432. Không đổi GPU để chữa logic. Local không GPU; máy chấm 2 ×32GB, mỗi model một card. Chi tiết revisions, SSH, tunnel/privacy/cleanup: [H200_SETUP.md](H200_SETUP.md), [A10080_SETUP.md](A10080_SETUP.md).

## Các mốc model trước, để đối chiếu

| Run | Đúng / sai / abstain | PA | Wall inference |
|---|---:|---:|---:|
| qwen100_20261102_162609_277432 | 0 / 0 / 100 | 0 | Không ghi ở bảng này |
| qwen100_20261102_173949_262542 | 30 / 7 / 63 | 0.23 | ~900 giây |
| qwen100_20261103_025723_858118 | 40 / 17 / 43 | 0.23 | ~2799 giây |
| qwen100_20261103_075509_622101 | 52 / 1 / 47 | 0.51 | ~1286 giây |
| h200_train100_bounded_20261103 | 66 / 18 / 16 | 0.48 | 1474.328 giây |
| h200_context_tools_probe100_20261103 | 69 / 9 / 22 | 0.60 | 1408.891 giây |
| h200_p0_p1_20261103 | 71 / 6 / 23 | 0.65 | 832.844 giây |
| **h200_debt_binding100_20261103** | **77 / 7 / 16** | **0.70** | **800.469 giây** |
| **h200_verifier_context100_20261104** | **75 / 3 / 22** | **0.72** | **1059.422 giây** |

Các run khác source, GPU/KV và điều kiện chia sẻ tài nguyên; không quy mức chênh cho một thay đổi. Bộ 100 đã xem trước và train từng được dùng phát triển; không có holdout doanh nghiệp sạch. Không dùng public để vá lỗi. Inference không đọc gold; đánh giá chỉ offline sau inference.

Chi tiết lịch sử trước khi làm sạch tài liệu: [STATUS snapshot](history/20261103_before_claude/STATUS.md). T6 Docker và các mở rộng candidate/fine-tune vẫn chưa nằm trong đợt sửa này.
