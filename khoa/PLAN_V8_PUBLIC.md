# v8 + M1 — trạng thái, lượt public tiếp theo và việc cho Codex (2026-11-05)

> **Đã có kết quả run v9, thay thế trạng thái/kỳ vọng trước chạy dưới đây:** xem [HANDOFF_V9_RESULTS_TO_CLAUDE.md](HANDOFF_V9_RESULTS_TO_CLAUDE.md). V9 gốc0.262; bỏ132 final fix-kept0.286; khôi phục48 lượt đầu0.270. Cả588 compute plan unavailable. Các chỉ dẫn nộp tiếp và dự đoán điểm trong tài liệu này cần được đánh giá lại theo kết quả mới.

Tài liệu này thay các ghi chú rời ngày 05/11 trong HANDOFF/STATUS. Chi tiết số liệu M0/M0b: [M0_COLAB.md](M0_COLAB.md). Kế hoạch tổng (giai đoạn, fine-tune, Docker): [REVIEW_PLAN_9B_4B.md](REVIEW_PLAN_9B_4B.md).

## 1. Tóm tắt

- Source hiện hành = **v8 + M1 + zero_guard** (mặc định của `run.py` và `colab_public_workflow.py`). Chưa có điểm public của source này.
- Mốc portal tốt nhất hiện có: **0.308** (biến thể `fast_agree` sinh từ log của public run cũ, source trước v7).
- Bước kế tiếp: chạy public1000 bằng `colab_g4.ipynb` (G4) hoặc `colab_run.ipynb` (A100 40 GB), nộp 3 file, áp quyết định theo mục 6.
- 250/250 CPU tests. Chưa commit.

## 2. Bằng chứng dẫn tới v8 + M1

| Bước | Dữ liệu | Kết quả | Kết luận |
|---|---|---|---|
| M0 (`results/m0_20261105_061244_015139`) | samples100_v2 | v7 58/1/41 PA 0.57; repair_accept 64/6/30 PA 0.58; first_thinking 56/1/43 PA 0.55 | Fast path 52/52 đúng; mất điểm ở code path. 4B `fix` không phân biệt được đúng/sai (22 đúng / 10 sai bị `fix`); `ok` 8/9 đúng. Thinking lượt đầu không lợi. |
| M0b (`results/m0b_20261105_091317_557595`) | samples100_v2 | v8_fallback **75/10/15 PA 0.65** | So cặp với v7: abstain→correct 20, abstain→wrong 7, correct→wrong 2. ~~compute-plan validated 47/48~~ sai: log ghi plan unavailable 57/57. |
| Portal (biến thể của public run cũ, base 0.286) | public1000 | `zero_guard` **0.304**; `fast_agree` **0.308** | 18 câu code path ra 0/rỗng không được `ok`: cả 18 sai. 262 câu fast có intent rule/LLM không đồng thuận: ≈133 sai / 129 đúng → bỏ cả nhóm gần hoà, cần trọng tài (M1). |

Công thức đọc biến thể: hai file chỉ khác ở tập câu S thì ΔPA × 1000 = (đúng − sai) của S nếu S chuyển abstain→đáp án, hoặc (sai − đúng) nếu chuyển đáp án→abstain.

Lưu ý: samples100_v2 cùng 30 doanh nghiệp với train; trên dev gần như mọi câu fast có intent đồng thuận (204/208), nên rủi ro doanh nghiệp mới chỉ đo được trên public.

## 3. Thay đổi source (so với v7)

| Thay đổi | File | Cờ / mặc định |
|---|---|---|
| Verifier không chặn: `ok` → nhận; `fix` → sửa một lần, sửa chạy ra đáp án thì nhận (không verify lại), sửa không chạy hoặc hết giờ → giữ đáp án đã review; review hỏng (`unreviewed`) không chặn | `datamate/agent.py` (`_code_path`) | `--repair_policy fallback` (CLI mặc định). `Agent` thư viện vẫn mặc định `verify` để test v7 giữ nghĩa |
| `zero_guard`: code path thuần ra 0 / list rỗng hoặc toàn 0 / bảng rỗng mà 4B không `ok` → abstain | `agent.py` (`zero_like`, cuối `_code_path`) | bật mặc định; tắt bằng `--no_zero_guard` |
| M1: intent rule ≠ intent LLM → chạy metric cả hai; trùng đáp án thì phát hành; không thì code path làm trọng tài: code trùng intent nào phát hành intent đó, không trùng / không ra đáp án → abstain. Log `fast_disagree = {selected, candidates, code, resolution}` với resolution ∈ `same_answer`, `corroborated_rules`, `corroborated_llm`, `code_conflict`, `no_code` | `agent.py` (`_arbitrate_disagreement`) | `--fast_disagree code` (CLI mặc định); `release` = hành vi cũ |
| Chuẩn hoá code trước static check: bỏ `from helpers/tables/tools/runtime import <tên runtime>`; bọc chương trình có `return` ngoài hàm (không bọc nếu gán lại biến runtime/helper/bảng, có `global`, `import *`). Audit ở `code_normalizations` | `datamate/code_normalization.py` | luôn bật |
| compute-plan timeout 30 → 60 s | `agent.py` caps | — |
| Feedback lượt sửa gọn: code, answer, error (2000 ký tự cuối), stdout (1500), tool call lỗi, review; bỏ `independent_evidence`/`helper_trace` (verifier vẫn nhận đủ) | `agent.py` (`repair_feedback`) | — |
| Profile `g4` (RTX PRO 6000 Blackwell 96 GB): 12 worker/seq, KV 16/6 GiB, prefill chunk 8192/4096, context 32768, device_limit 48 GiB | `runtime_profiles.py`, `start_servers.py`, `colab_public_workflow.py` | `--profile g4` |
| `--first_code_thinking` (M0, không dùng) | `agent.py`, `run.py` | tắt |

Tools mới:
- `tools/compare_m0.py` — so nhiều run trên một split có gold (sau inference).
- `tools/public_variants.py` — từ logs của một run (không gold) sinh `submission_{base,zero_guard,fast_agree,disagree_release_fast,disagree_release_code}.jsonl` + `variants_summary.json` (số câu đổi, ID). `--split_dir` (chỉ dev) chấm offline.

Tests mới: `tests/test_m0_flags.py`, `tests/test_code_normalization_m0.py`, `tests/test_m1_disagree.py`, test profile g4 trong `tests/test_runtime.py`.

## 4. Cách chạy public1000

Package: `khoa/drive_upload_public_v9/khoa` (0.8 MB, gitignored) → upload thành `MyDrive/ZAIC/khoa` (đổi tên thư mục cũ trước). Cần sẵn `MyDrive/ZAIC/data_raw/public_test` và `MyDrive/ZAIC_assets`.

| Notebook | GPU | Profile | Ghi chú |
|---|---|---|---|
| `colab_g4.ipynb` (khuyến nghị) | G4 96 GB | `g4`, 12 worker | Cell preflight sm_120 (torch arch list, BF16 matmul, import vLLM) dừng sớm nếu wheel không hỗ trợ Blackwell. Lần đầu biên dịch lại cache (khoá theo tên GPU), cuối notebook lưu lên `ZAIC_assets/compiled`. |
| `colab_run.ipynb` | A100 40 GB | `a10040`, 6 worker | Giống tải máy chấm hơn, chậm hơn. |

Cả hai: ngân sách chẩn đoán `TOTAL_BUDGET=25200` s (máy chấm vẫn 6 h); resume bằng `RESUME_RUN_NAME`; cuối notebook chạy `tools/public_variants.py` (lỗi ở bước này không ảnh hưởng file nộp chính), save-compiled, flush Drive, trả GPU.

Đầu ra:
- `MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl` (= `variants/submission_base.jsonl`)
- `MyDrive/ZAIC/SUBMIT_PUBLIC/variants/` — 5 biến thể + `variants_summary.json`
- `MyDrive/ZAIC/khoa/results/public1000_g4_<ts>/` (hoặc `public1000_<ts>/`) — logs từng câu, server logs, `run_status.json`, debug bundle.

Nộp portal (giới hạn 5 lần/ngày): `submission.jsonl`, `variants/submission_disagree_release_fast.jsonl`, `variants/submission_disagree_release_code.jsonl`. `zero_guard`/`fast_agree` trên run mới gần như trùng `base` (zero_guard đã trong agent) nên không cần nộp.

## 5. Kỳ vọng sau khi chạy

### Thời gian (ước lượng, chưa đo)

Dựa trên log public cũ (code path ≈ 170–180 s/câu, fast ≈ 6 s) và M1 đưa thêm ≈ 220 câu qua code path: ≈ 100k giây-câu.

| | A100 40 GB, 6 worker | G4, 12 worker |
|---|---|---|
| Inference 1000 câu | ~5–6 h (~20 s/câu) | ~2.5–3.5 h (~10–12 s/câu) |
| Setup | ~10–15 phút | ~30 phút lần đầu, sau đó ~10–15 phút |
| Tỉ lệ | 1× | ~1.7–2× (chủ yếu nhờ 12 worker; từng request chỉ nhanh ~1.1×) |

Rủi ro: kernel vLLM 0.33 trên sm_120 kém tối ưu hơn Ampere; 12 worker làm mỗi request chậm hơn nên các stage có timeout cố định (code 100/150 s, plan 60 s, verify 45 s) có thể timeout nhiều hơn so với máy chấm 6 worker.

### Điểm

- Sàn hợp lý: **≥ 0.31** (zero_guard đã có; v8 không làm fast path đồng thuận thay đổi).
- Kỳ vọng: **~0.33–0.40**, nếu (a) code path v8 trên doanh nghiệp mới đúng nhiều hơn sai rõ rệt (dev: ~70% trên câu trả lời), (b) M1 phân giải được phần lớn 262 câu không đồng thuận với độ chính xác cao hơn 50%. Đây là ước lượng, không phải số đo.
- Nếu `base` < 0.308: v8/M1 trên doanh nghiệp mới tệ hơn giả định → đọc log (mục 7, T1) trước khi đổi gì.

### Những gì log phải cho thấy (không cần gold)

- `run_status.json` completed, 1000 dòng; không có câu nào `global time budget exhausted`.
- Blackwell preflight OK (chỉ G4) — đây cũng là tín hiệu đầu tiên cho stack máy chấm 5090.
- Phân bố `fast_disagree.resolution` trên ≈ 260 câu: kỳ vọng phần lớn `corroborated_*` hoặc `same_answer`; nếu `no_code` chiếm đa số thì code path đang hỏng/timeout trên doanh nghiệp mới.
- Code path: tỉ lệ timeout (`ReadTimeout`, `generation_errors`), static block, `code_ctx_full`, `zero_guard_answer`, `code_fallback` so với M0b (static 11/48, ctx full 2/48).
- s/câu theo path (fast / code / fast+code) để so với A100.

## 6. Quy tắc quyết định sau portal

Gọi P(x) là PA portal của file x.

1. `base` là cấu hình mặc định mới nếu P(base) > 0.308. Nếu không, giữ source nhưng chưa khoá; làm T1 trước.
2. `disagree_release_fast` (trả lại đáp án fast cho câu M1 abstain): nếu P − P(base) ≥ +0.005 → đổi resolution `no_code`/`code_conflict` thành phát hành `selected`; nếu ≤ −0.005 → giữ abstain; ở giữa → giữ abstain (ít rủi ro hơn).
3. `disagree_release_code` (phát hành đáp án code khi code không trùng intent nào): cùng ngưỡng; nếu có lợi → `code_conflict` phát hành `code`.
4. Nếu cả 2 và 3 cùng có lợi thì chỉ áp dụng cái lớn hơn cho tập `code_conflict` (hai biến thể chồng nhau ở tập này); `no_code` theo kết quả 2.
5. Mỗi quyết định chỉ dùng điểm tổng của portal, cho đúng các tập câu xác định từ log; không chỉnh theo từng câu, không suy luận nhãn từng câu.

## 7. Việc cho Codex (theo thứ tự)

**T1 — Phân tích run public mới (không gold).** Viết `analysis/public1000_<ts>.md`: phân bố path, `fast_disagree.resolution`, `code_fallback`, timeout theo stage, static block còn lại, `code_normalizations`, `zero_guard_answer`, thời gian theo path, so với run cũ `results/public1000_20261104_043027_524594` (PA 0.286). Ghi điểm portal 3 file và quyết định theo mục 6.

**T2 — Áp quyết định portal vào agent.** Thêm lựa chọn resolution cho câu M1 chưa phân giải (ví dụ `--fast_unresolved {abstain,fast,code}`), mặc định theo mục 6; test tương ứng trong `tests/test_m1_disagree.py`.

**T3 — Sửa rẻ còn lại ở code path** (từ log M0/M0b, áp chung, không theo ID):
- Model gọi `P.date`, `P.mask`, `P.select_period`, `tools.round_money`, import `today`: hoặc thêm alias/lỗi gợi ý đúng tên trong `helpers.Periods`/`verified_tools`, hoặc bổ sung ví dụ đúng trong prompt.
- ~13 lỗi `Invalid comparison between dtype=datetime… and str`: chuẩn hoá cột ngày khi nạp hoặc mở rộng `normalize_date_literals`.
- `return` ngoài hàm vẫn bị chặn khi chương trình gán lại biến bảng: đổi tên biến cục bộ khi bọc hàm.
- Tràn context 32k (≈2% lượt code): cắt `MEASURED DATA STRUCTURE`/examples theo ngân sách token trước khi gọi.

**T4 — Docker offline cho 2 × RTX 5090 (rủi ro lớn nhất, bắt đầu song song ngay khi T1 xong).** Profile mỗi model một card (9B card 0, 4B card 1, `device_limit_gib` 30), 6 worker; đo 500 câu < 6 h kể cả load; chạy hai lần cùng source để kiểm tất định |ΔPA| ≤ 0.03; preflight sm_120 của notebook G4 cho biết wheel stack có chạy Blackwell không. Mục tiêu: khoá source ~12/11, nộp solution lần 1 ~10–11/11 (bản dự phòng), lần 2 trước 16/11 23:59.

**T5 — Sinh dữ liệu fine-tune (tuỳ chọn, phiên G4 riêng, không chung GPU với public run).** Chạy flow v8 trên `data_raw/train` (3000 câu) trừ 100 ID của `samples100_v2`; tách sẵn ~6 doanh nghiệp làm holdout; `tools/build_verifier_set.py` trích candidate verify + nhãn gold; thêm nhãn intent đúng/sai cho fast path (`metric_run` so gold) làm silver label. Ước lượng ~4–5 h trên G4. Notebook `colab_g4_datagen.ipynb` **chưa được tạo**.

**T6 — Fine-tune verifier 4B (LoRA, merge vào weights)** nếu T5 xong trước ~09/11; đánh giá trên holdout theo doanh nghiệp, không dùng samples100_v2 nếu đã lẫn vào train. Nếu 4B mới tách được đúng/sai, cân nhắc cho `ok`/`fix` chặn lại ở chế độ chính xác cao.

## 8. Ràng buộc giữ nguyên

- Inference không đọc `answers.jsonl`; gold chỉ dùng sau inference (`evaluate.py`, `compare_m0.py`, `public_variants.py --split_dir` trên dev).
- Không logic theo ID câu hỏi / doanh nghiệp; không chỉnh theo từng câu public; điểm portal chỉ dùng cho vài quyết định chính sách như mục 6.
- Không sửa `data_raw/` hay README gốc của cuộc thi; mọi thay đổi trong `khoa/`.
- Không commit/push khi người dùng chưa yêu cầu. Key chỉ ở `khoa/remote/.state` (gitignored). H200 không còn dùng.
- Cuộc thi: tối đa 2 lần nộp solution, 5 lần nộp public/ngày, hạn 16/11 23:59; máy chấm 2 × RTX 5090 32 GB, ~500 câu / 6 h, model ≤ 15B tổng (9B + 4B = 14.31B).

## 9. Bản đồ file

| Mục đích | Đường dẫn |
|---|---|
| Agent / policy | `datamate/agent.py`, `datamate/code_normalization.py` |
| CLI / workflow | `run.py`, `colab_public_workflow.py`, `start_servers.py`, `runtime_profiles.py` |
| Notebook public | `colab_g4.ipynb`, `colab_run.ipynb` |
| Notebook dev | `colab_m0.ipynb`, `colab_m0b.ipynb` (`m0_baseline/v7` = baseline đóng gói, gitignored) |
| Tools | `tools/public_variants.py`, `tools/compare_m0.py`, `tools/build_verifier_set.py` |
| Kết quả | `results/m0_20261105_061244_015139`, `results/m0b_20261105_091317_557595`, `results/public1000_20261104_043027_524594` |
| Biến thể của run cũ đã nộp | `../SUBMIT_PUBLIC/old_run_variants_20261104/` |
| Package upload | `drive_upload_public_v9/khoa` (public), `drive_upload_m0b/khoa` (dev) |
