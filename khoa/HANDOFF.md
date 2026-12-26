# Bàn giao — tiếp tục sau run H200 P0/P1 (PA 0.65)

> **ĐỌC TRƯỚC — 14/11/2026:** [Bàn giao MoLab cho Claude](HANDOFF_MOLAB_TO_CLAUDE_20261114.md)
> và [Round4](HANDOFF_ROUND4_20261114.md). Nội dung H200/v10 bên dưới là lịch sử;
> không dùng làm trạng thái train/checkpoint/public hiện tại.

> **ĐỌC TRƯỚC NHẤT — 2026-11-06 (Claude): [HANDOFF_V10_TO_CODEX.md](HANDOFF_V10_TO_CODEX.md).** Tổng hợp mọi phép đo public (0.337 là file ghép), 4 bản sửa dữ liệu/intent giải thích toàn bộ lỗi revenue, 3 bản sửa routes, gói `drive_upload_v10_fix`, việc tiếp theo theo thứ tự. Các khối bên dưới là lịch sử.

> **ĐỌC TRƯỚC NHẤT — 2026-11-05 (Claude): [PLAN_V10_VOTE.md](PLAN_V10_VOTE.md).** Mốc public 0.337 (file ghép 2 run, không phải solution): đáp án pure-code không trùng một lần sinh code độc lập chỉ đúng 32%. Việc tiếp: code path v10 sinh K chương trình → chạy → bỏ phiếu (cờ `--code_vote`), hiệu chỉnh trên train, rồi public + Docker 2×5090. Các khối bên dưới là lịch sử.

> **Bàn giao mới nhất sau public v9 và hai biến thể: [HANDOFF_V9_RESULTS_TO_CLAUDE.md](HANDOFF_V9_RESULTS_TO_CLAUDE.md).** Điểm0.262→0.286 khi bỏ132 final fix-kept; khôi phục48 lượt đầu đạt0.270. Cả hai nhóm48/84 đều đóng góp âm trong run này; 588/588 compute plan thất bại. Source policy chưa đổi trong đợt chẩn đoán. Đọc file mới trước các chỉ dẫn “chưa có điểm public” bên dưới.

> **ĐỌC TRƯỚC — trạng thái 2026-11-05 (Claude): [PLAN_V8_PUBLIC.md](PLAN_V8_PUBLIC.md).** Source hiện hành = v8 + M1 + zero_guard (mặc định CLI), chưa có điểm public. Mốc portal tốt nhất 0.308 (biến thể của public run cũ). M0b dev: 75/10/15 PA 0.65. Việc tiếp: chạy public1000 bằng `colab_g4.ipynb` (package `drive_upload_public_v9/khoa`), nộp 3 file, quyết định theo mục 6, rồi T1–T6 (phân tích, áp quyết định, sửa rẻ code path, Docker 2×5090, dữ liệu + fine-tune verifier). Số liệu M0/M0b: [M0_COLAB.md](M0_COLAB.md). 250/250 CPU tests, chưa commit. Các khối bên dưới là lịch sử.

> **SOURCE HIỆN HÀNH 2026-11-04 — đọc trước:** [PLANNING_ASSETS.md](PLANNING_ASSETS.md). Debt binder không còn trong answer path; code fallback dùng manifest chung → probe → typed compute plan → code → versioned primitive audit/CPU evidence → 4B claim checks → repair được review lại. CPU acceptance 223/223, mock100 0 lỗi; chưa có GPU/model score. Các đoạn dưới nói binder active hoặc số test cũ là lịch sử. Không resume run source cũ; GPU profile giữ nguyên.

> **ĐỌC TRƯỚC — source hiện hành sau public1000 2026-11-04:** [GENERALIZATION_RELEASE.md](GENERALIZATION_RELEASE.md) mô tả đợt sửa theo yêu cầu mới của người dùng, bao gồm thay policy cũ 1 verify thành review cả repair (tối đa 2 verify), code đầu non-thinking/repair reasoning, guard fast/selector/time/parser và namespace/date fixes. [Run public cũ PA0.286](analysis/public1000_20261104_043027_524594.md) hoàn tất1000, không phải source mới. Chưa có score GPU của bản sửa; chỉ CPU/synthetic/mock. Các chỉ dẫn lịch sử dưới đây cấm đổi policy trong phạm vi P0/P1 đã được yêu cầu mới thay thế; GPU/model/privacy/gold/ID constraints vẫn giữ.

> **Source dùng cho Colab đã cập nhật 2026-11-04:** NEXT_FIXES 1–3 đã triển khai và CPU/replay đạt; xem [analysis/next_fixes_cpu_20261104.md](analysis/next_fixes_cpu_20261104.md). Chưa có GPU/model score cho source này. Không thay verifier policy, sampling, budgets hay A100 profile. Public1000 sẽ là GPU run đầu tiên; sau run phải phân tích artifacts, không quy replay thành accuracy.

> **Setup mới 2026-11-04:** không chạy H200 nữa. `colab_run.ipynb` đã được thay bằng luồng public eval 1000 câu cho Colab Pro A100 40 GB: public split thật, resume, 5,5 giờ budget, không gold/evaluate, validator/canonicalizer và file nộp `MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl`, cleanup + unassign trong finally. **Chưa có kết quả public mới** và chưa triển khai NEXT_FIXES 1–3. Đọc [PUBLIC_EVAL_COLAB.md](PUBLIC_EVAL_COLAB.md) trước khi chạy.

> **Cập nhật cuối của Claude (2026-11-04) — đọc trước tiên:**
> - **H200 đã bị thu hồi.** Không còn GPU; mọi số đo phía dưới là lịch sử. Mục GPU nào cần chạy phải tìm máy khác (Colab A100: [A10080_SETUP.md](A10080_SETUP.md)) hoặc dừng ở CPU/mock.
> - **Public test (1000 câu) chưa có kết quả**: job detached đã chạy tới 37/1000 rồi mất quyền trước khi fetch. Chi tiết và cách chạy detached: [H200_SETUP.md](H200_SETUP.md).
> - **Việc sửa tiếp theo, đã phân tích trên log run 100 câu mới nhất (75/3/22, PA 0.72): [NEXT_FIXES.md](NEXT_FIXES.md).** Toàn bộ điểm mất ở code path (fast path 54/54 đúng). Thứ tự: (1) shim sandbox cho `helpers`/`tables`/`tools`/tên bảng + kiểm tĩnh AST, ~13/41 lỗi execution; (2) `code_response` không chạy văn xuôi khi thinking cạn budget, thử `presence_penalty`, ~6 SyntaxError; (3) debt binder trích dẫn bằng ID thay chép nguyên văn (0/6 dispatch, so với markdown thô là nguyên nhân chính); (4) **giữ** chính sách verify→repair: tính trên điểm cuối nó net +18 so với +9 khi bỏ verifier và +7 khi `fix`→abstain — trái với kết luận "4B kém đi" của báo cáo verifier-context; (5) đo tất định bằng hai run cùng source.
> - Không có thay đổi source `datamate/` nào sau run verifier-context; chỉ thêm `remote/public_job.sh`, lệnh `public-*` trong `remote/h200.sh`, `setup-runner`/`job-*` trong `remote/remote_ops.sh`. Chưa commit.

> **Mốc mới 2026-11-04:** verifier-context đã full100 trên H200: **75 đúng / 3 sai / 22 abstain, PA0.72**, 0 lỗi, inference 1059.422s. Kỹ thuật/evidence/cleanup đạt nhưng chất lượng phân loại 4B không đạt giả thuyết: `ok` 8 đúng/2 sai, `fix` 18 đúng/12 sai, false-fix **69.231%**. Không tiếp tục tối ưu theo 3 ID sai. Bước hợp lý là replay candidate cố định không lộ label để giảm false-fix trước khi đổi policy. Đọc [analysis](analysis/h200_verifier_context100_20261104.md) và [receipt](validation/h200_verifier_context100_acceptance.json).

> **Run H200 mới nhất đã hoàn tất: 77 đúng / 7 sai / 16 abstain, PA 0.70**, inference **800.469 giây**; 0 lỗi runner/infrastructure, probe **56/56** completed. **Debt binding chưa đạt hiệu quả thực tế: 3 declined + 3 invalid, 0 dispatch, cả 6 câu công nợ abstain.** Không quy PA tăng cho binding. Peak 9B/4B **29.14/17.33 GiB**, đã stop/clean, source không đổi trong run. Chi tiết: [báo cáo run](analysis/h200_debt_binding100_20261103.md), [receipt](validation/h200_debt_binding100_acceptance.json). Những số “chưa chạy GPU” phía dưới là snapshot trước run này.

Cập nhật 2026-11-03 tối. Workspace: **`D:/viettle-sql-agent`**. Mọi thay đổi chỉ trong `khoa/`. Chưa commit/push.

> **Mới nhất:** Claude đã sửa **P0** (agent/runner không còn trả None, lỗi cô lập theo câu, giữ traceback) và **P1** (`probes.OPS` là contract chung cho schema/validator/prompt). 153/153 CPU tests, mock100 0 lỗi. Run H200 `results/h200_p0_p1_20261103/`: **71 đúng / 6 sai / 23 abstain, PA 0.65**, 0 lỗi runner, probe 53/3/44 (0 lỗi số cột), 1/103 execution gọi tools (thất bại vì kwarg bịa). Chi tiết: [analysis/h200_p0_p1_20261103.md](analysis/h200_p0_p1_20261103.md). **Việc tiếp: P2 → P3**; phần “Hiện trạng” bên dưới mô tả run PA 0.60 trước khi sửa, giữ để đối chiếu.
>
> **Kế hoạch mở rộng (phạm vi chốt hiện tại chỉ registry gọn + debt binding + offline scorer):** [PLAN_TOOLS_VERIFIER.md](PLAN_TOOLS_VERIFIER.md): T (registry tools tổng quát) → B (P2 binding/dispatch) → V (verifier 4B: bộ đo phát lại, prompt checklist có bằng chứng, chính sách sau `fix`). Kế hoạch này thay mục P2 của IMPROVEMENT_PLAN.
>
> Hướng fine-tune và lựa chọn model đã được khảo sát sơ bộ trong hội thoại (chưa ghi thành tài liệu): ưu tiên LoRA 4B làm verifier từ lời giải thu trên train chia theo doanh nghiệp, rồi RFT/ORPO cho stage code của 9B; Qwen3.5-9B + 4B = 14.31B tham số (tính cả vision), chưa có model ≤15B nào chắc chắn tốt hơn. Hạn nộp Docker 16/11.

## Kết quả GPU sau registry/debt — ưu tiên thực tế tiếp theo

Run `h200_debt_binding100_20261103` đã xong **77/7/16, PA0.70**, 0 runtime/infra error. **0/6 debt bind dispatched**: thiếu hiểu giao thức filters, bài toán ngoài balance API, bịa quote/cột, một response bị cắt. Không gọi P2 thành công về chất lượng chỉ vì PA tăng. Đọc `analysis/h200_debt_binding100_20261103.md` trước khi chọn hướng sửa.

Đề xuất cần chốt trước code: model chọn source reference ID/span do local trích sẵn thay 5 đoạn quote dài; phân biệt balance/incurred/collected; thêm ví dụ binding JSON synthetic; giải quyết lookup khách nếu cần. Delivery3 sai đã xác nhận cần distinct event key, nhưng mở rộng event binding phải được chốt scope. Không tự nới validator, tăng budget, đổi verifier hoặc fine-tune để ép dispatch.

Artifact run có `binding_audit.json`, `wrong_answer_audit.json`, `delivery_grain_audit.json`, các audit counterfactual ngày/status chưa giải thích đủ ba price/slow cases. Không đưa ID/hằng số/đáp án từ đây vào inference.

## Việc tiếp sau phạm vi đã chốt

Registry 4 tools, debt-only bind/dispatch, 20 test mới, synthetic fixtures và fixed-candidate verifier scorer đã làm; đọc [DEBT_BINDING.md](DEBT_BINDING.md) trước phần lịch sử dưới. Full P2 còn thiếu inventory/delivery binding; V1/V2/fine-tune chưa làm.

Bước tiếp hợp lý: smoke schema `bind` trên service hiện có, rồi một run100 H200 regression output mới khi tiếp tục phần GPU. Đo eligible/declined/invalid/dispatched/tool_failed và debt outcomes; không dùng PA 0.65 cho source mới. GPU config và chính sách 1 verify giữ nguyên. Không tự mở rộng verifier policy/fine-tune vì chúng chưa nằm trong scope đã chốt.

Bộ đo verifier offline ở `results/verifier_fixed_candidates_20261103/`: 82 records/54 câu/24 doanh nghiệp đã xem. Dùng request projection không chứa nhãn, không dùng historical repairs để chấm feedback mới. Chưa chạy/replay 4B trên GPU.

## Bắt đầu ở đây

1. Đọc [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md): kế hoạch chi tiết **P0 → P1 → P2 → P3 → P4**, có tiêu chí nghiệm thu từng việc.
2. Đọc [STATUS.md](STATUS.md): số đo và trạng thái thật, cấu hình đã chốt.
3. Đọc [AGENT_FLOW.md](AGENT_FLOW.md): pipeline đang có; phần cuối phân biệt flow dự kiến sau sửa.
4. Đọc [phân tích run100 mới](analysis/h200_context_tools_probe100_20261103.md), sau đó [CONTEXT_TOOLS_PROBE.md](CONTEXT_TOOLS_PROBE.md) và [CONTEXT_TO_9B.md](CONTEXT_TO_9B.md).
5. Khi cần GPU, đọc [H200_SETUP.md](H200_SETUP.md); Colab xem [A10080_SETUP.md](A10080_SETUP.md). Root [README](../README.md) chỉ đọc khi cần đối chiếu yêu cầu/chấm điểm.

## Hiện trạng đã kiểm chứng

Run model thật mới nhất: `results/h200_context_tools_probe100_20261103/`, **100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**. Inference 1408.891 giây (23 phút 29 giây), toàn workflow 1716.735 giây. Cùng 100 câu/30 doanh nghiệp với run cũ PA 0.48; đây là tập đã xem, không phải holdout mới.

- Peak VRAM coder **29.185546875 GiB**, verifier **17.255859375 GiB**. Hai server đã dừng, key phiên xóa, cleanup xác nhận; môi trường/weights/compiler được giữ để tái dùng.
- Có **6 câu lỗi runner** `NoneType.get`, đã tính trong 22 abstain; không được mô tả run là hoàn toàn không lỗi. Exception gốc của sáu câu chưa được giữ, chưa xác nhận nguyên nhân thực tế.
- Có mock độc lập tái hiện đường `final=None` → `validate_prediction(None)` → lỗi `.get()`. Handler ngoài có thể ảnh hưởng phần còn lại của batch.
- Probe: **50 calls, 34 completed, 16 unavailable** do contract số cột không thống nhất; 98 checks thực thi. Model chỉ yêu cầu describe/find_values/date_bounds, không yêu cầu key/join.
- **0/92 execution gọi checked tools**, không có audit công cụ. Library có và test CPU đạt; chưa có hiệu quả thực tế của tools trên model thật. Không quy mức tăng PA cho tools.
- CPU suite gần nhất: **146/146**, 20.570 giây. Mock CLI 100 câu hoàn toàn tự tạo: 100 rows/logs, 0 lỗi, 20.781 giây; mock không đo accuracy.

## Làm tiếp theo thứ tự nào?

| Ưu tiên | Việc | Đọc/sửa source chính | Trạng thái |
|---|---|---|---|
| P0 | Prediction không None, lỗi theo câu, traceback/stage gốc, giữ stop khi server chết | `datamate/agent.py`, `run.py`; test `tests/test_runner_isolation.py` | **Xong**, run thật 0 lỗi |
| P1 | Đồng bộ schema/prompt/validator probe theo từng op | `datamate/probes.py` (`OPS`), `prompts.py`, `warmup_servers.py` (stage probe) | **Xong**, run thật 0 lỗi số cột |
| P2 | Registry và debt-only binding/dispatch đã đạt CPU/mock | `tool_specs.py`, `debt_binding.py`, `verified_tools.py`, `sandbox.py`, `agent.py` | Chưa đo GPU; inventory/delivery binding chưa làm |
| P3 | Công nợ trước, rồi tồn kho/lô, theo runtime rules | tools/binding/helpers/semantic phù hợp | Chưa sửa |
| P4 | CPU/synthetic acceptance → một run GPU regression → báo cáo đủ | tests, CLI, remote orchestration, offline analyzers | Đã chạy cho P0/P1; lặp lại sau P2/P3 |

P0/P1 phải có test CPU trước khi tiến P2. Tiêu chí chi tiết ở kế hoạch; không chỉ thêm prompt hoặc hết traceback rồi đánh dấu hoàn tất. Không thêm planner/reviewer/candidate model call, không đổi budget GPU để che lỗi.

## Bằng chứng và artifact cần giữ

Tất cả đường dẫn dưới đây tương đối với `khoa/`:

- Báo cáo đọc nhanh: `analysis/h200_context_tools_probe100_20261103.md`.
- Run gốc: `results/h200_context_tools_probe100_20261103/` chứa submission, report, 100 logs, debug_bundle.zip, analysis_summary, feature_audit, run_snapshot, server_logs và cleanup_status.
- Mock tái hiện lỗi: `results/h200_context_tools_probe100_20261103/error_reproduction.json`. `initialization_errors.json` rỗng nghĩa là không tái hiện khi dựng lại init, **không phải đã sửa lỗi**.
- Receipt: `validation/h200_context_tools_probe100_acceptance.json`; CPU receipt/log: `validation/context_tools_probe_acceptance.json`, `context_tools_probe_tests.log`.
- Mốc cũ: `results/h200_train100_bounded_20261103/` (**66/18/16, PA 0.48**). Không ghi đè hai thư mục run này.
- Hash câu hỏi dùng lại: `9cc59ccad3290f7c1fc2893620dcdbcba9d64f8fb971d7027fa87fe7393bf480`.
- `results/`, caches và `remote/.state/` bị gitignore. Nếu sang clone/máy khác, chúng có thể không đi cùng Git; dùng bundle ở local và chuyển qua nơi riêng tư nếu cần, không upload lên H200 dùng chung.
- Các bản tài liệu trước khi làm sạch handoff ở [history/20261103_before_claude](history/20261103_before_claude/HANDOFF.md); chỉ để tra cứu, không dùng làm trạng thái hiện hành.

## Ràng buộc bắt buộc

- Chỉ sửa trong `khoa/`; không sửa `data_raw/`, root README hoặc dữ liệu chấm. Git đang có nhiều sửa/new files chưa commit từ các phiên trước: giữ chúng, không reset/clean, không commit/push nếu chưa được yêu cầu.
- Local Windows không GPU: chỉ CPU/mock/synthetic. Dùng PowerShell/Git Bash đúng đường dẫn, không khởi động model local.
- Không đọc `answers.jsonl` trong inference; không hardcode theo business_id/question_id/tên shop/đáp án. Không thêm luật/alias/few-shot từ public hay những câu sai hiện tại. Gold chỉ dùng offline đánh giá sau inference; báo rõ bộ 100 không còn là holdout.
- Hai checkpoint BF16 cố định, tổng không thêm model: Qwen/Qwen3.5-9B rev `c202236235762e1c871ad0ccb60c8ee5ba337b9a`; Qwen/Qwen3.5-4B rev `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a`.
- H200 KV **11/8 GiB**; Colab/máy chấm KV **6/1.5 GiB**; mỗi model **<30 GiB**. Workers/inflight/sequences **6**, context **32768**, prefill **2048**. Không đổi cấu hình GPU đã chốt. Máy chấm 2 card ×32GB, mỗi model một card.
- Mặc định **2 lượt code, tối đa 2 verify, 300 giây/câu**; mọi bản code cuối cần ok, không tự nhận repair. Probe **1 request/3 checks/512 token/5 giây tổng local**. Thinking/budget theo GENERALIZATION_RELEASE; không thêm voting/independent candidate hay plan/plan_verify cũ. GPU profile giữ nguyên.
- H200 dùng chung: SSH alias `h200`, container `airace-code`, user `coder`; chỉ generic service/model/toolchain được ghi trong `/home/coder/hoangnh279/viettle-sql-agent`. Không chuyển source dự án, dataset/câu hỏi file, report/bundle hay tài liệu nhận diện lên remote.
- Người dùng **đã cho phép prompt thật vào RAM/GPU H200** với alias tên nhạy cảm tại local, không lưu payload/log request trên remote, không upload file dữ liệu. Giữ điều kiện đó, không hỏi lại chỉ vì chuyển agent. File kết quả/reasoning/bundle giữ local. Chạy xong phải stop/clean cả khi lỗi, chỉ dừng process của mình.

## Lệnh cần dùng

Từ repo root, PowerShell cho CPU:

```powershell
$env:PYTHONIOENCODING='utf-8'
$env:DATAMATE_CACHE='khoa/.cache_local'
python -m unittest discover -s khoa/tests
```

Chạy test mục tiêu theo tên file khi đang sửa, sau thay đổi source cuối mới chạy toàn suite. Không chạy validate_metrics/public/gold hàng loạt chỉ để kiểm P0/P1. Mock100 phải dùng fixture giả và thư mục output mới; [script hiện có](validation/context_tools_probe_smoke.py) từ chối ghi đè kết quả cũ.

Khi đã đạt CPU acceptance và tới P4, Git Bash:

```bash
bash khoa/remote/h200.sh status
ALLOW_REMOTE_INPUT=1 bash khoa/remote/h200.sh all khoa/results/h200_p0_p3_NEW_RUN
python khoa/tools/analyze_service_run.py khoa/results/h200_p0_p3_NEW_RUN
python khoa/tools/analyze_probe_run.py khoa/results/h200_p0_p3_NEW_RUN --previous khoa/results/h200_context_tools_probe100_20261103
```

Đổi `NEW_RUN` thành tên mới, không ghi đè. `all` có warmup/evaluate/export/finally stop+clean; `run` riêng không tự tạo cleanup trap. Không sửa script Bash khi nó đang được process đọc. Local tunnel **18000/18001** → remote **8000/8001**; tránh service khác ở local 8001. Git Bash thực tế: `E:/Git/bin/bash.exe`.

## Prompt tiếp tục

> Đọc khoa/DEBT_BINDING.md, HANDOFF.md, STATUS.md, AGENT_FLOW.md và PLAN_TOOLS_VERIFIER.md. Source mới đã có registry 4 tools + debt-only binding/dispatch + bộ đo verifier offline, 177 CPU tests và mock100 0 lỗi; chưa có model run mới. PA 0.65 thuộc run trước sửa. Nếu tiếp tục kiểm GPU, smoke BIND_SCHEMA trước, rồi một full100 regression output mới với source đóng băng, giữ profile/KV/model/budgets/privacy/cleanup như cũ. Đo bind eligible/decline/invalid/dispatched/tool_failed và audit/outcomes, không gán mock thành accuracy. Không tự đổi policy verifier hoặc fine-tune; inventory/delivery binding chưa nằm trong scope đợt đã chốt. Không đọc gold trong inference, không logic theo ID/doanh nghiệp, không phát triển dựa public, không sửa ngoài khoa/ hay reset/commit/push Git. Bộ verifier offline đã xem có 82 candidate/54 câu/24 doanh nghiệp, không phải holdout.
