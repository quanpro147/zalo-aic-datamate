# PLAN v10 — code path "sinh nhiều chương trình → chạy → bỏ phiếu"

> **ĐỌC TRƯỚC NHẤT — 2026-11-06 (Claude): [HANDOFF_V10_TO_CODEX.md](HANDOFF_V10_TO_CODEX.md).** Tổng hợp mọi phép đo public (0.337 là file ghép), 4 bản sửa dữ liệu/intent giải thích toàn bộ lỗi revenue, 3 bản sửa routes, gói `drive_upload_v10_fix`, việc tiếp theo theo thứ tự. Các khối bên dưới là lịch sử.

> **Trạng thái 2026-11-06:** run hybrid dev100 đạt 63 đúng / 7 sai / 30 abstain, PA 0.56; K=2 replay đạt 0.58 nhưng vẫn dưới v8 dev 0.65. Kết quả chỉ ra đồng thuận hai mẫu cùng prompt bị tương quan lỗi. Source tiếp theo đã chuyển sang `routes`: Pandas schema-first + SQL query-plan + decomposition, yêu cầu ít nhất hai route family đồng ý; warmup chỉ kiểm stage được dùng. Xem [V10_A100_TEST.md](V10_A100_TEST.md).
>
> **06/11 (Claude):** đã sửa 3 vấn đề review (song song + cap repair, fast path giữ luật cũ sau cờ, tập hiệu chỉnh `calib300_code`); gói mới `drive_upload_v10_routes_calib`. Portal 06/11: fast-only 0.286 → fast path 349 đúng / 63 sai (85%); phần không-fast của file 0.337 là 68/17. Chi tiết `submit_public_v9/diagnostic_fast_only/portal_result.json`.

Cập nhật **2026-11-05 (Claude)**. Đây là tài liệu hiện hành; nó thay thế mục "việc tiếp theo" trong [HANDOFF_V9_RESULTS_TO_CLAUDE.md](HANDOFF_V9_RESULTS_TO_CLAUDE.md) và [PLAN_V8_PUBLIC.md](PLAN_V8_PUBLIC.md). Hạn nộp solution: **16/11 23:59** (tối đa 2 lần nộp solution; 5 lần nộp public/ngày).

## 1. Tóm tắt

- Mốc public tốt nhất hiện tại: **0.337**, file `submit_public_v9/diagnostic_agreement_filter/submission_agreement_filter.jsonl`. Đây là **file ghép từ 2 run** (04/11 và v9), không phải đầu ra của một hệ thống chạy được; không dùng làm solution.
- Bằng chứng chính: đáp án pure-code của v9 **không** trùng đáp án của một lần sinh code độc lập (run 04/11) chỉ đúng **32%** (45 đúng / 96 sai). Bỏ chúng: 0.286 → 0.337.
- Verifier 4B gần như không phân biệt đúng/sai (mục 2). Compute plan chưa từng hợp lệ (0/588 public, 0/57 dev).
- Hướng v10: code path sinh **K chương trình độc lập**, chạy hết, **chỉ trả lời khi ≥2 chương trình ra cùng đáp án**; 4B không còn quyết định đáp án; bỏ plan. Mục tiêu: đạt online mức ≥0.33 bằng một hệ thống duy nhất.

## 2. Bằng chứng (điểm portal do người dùng báo; số đúng/sai suy từ PA=(đúng−sai)/1000)

| File | PA | Suy ra |
|---|---:|---|
| Run 04/11 base (`dac4e04`, policy verify) | 0.286 | 828 trả lời |
| 04/11 + zero_guard | 0.304 | 18 câu 0/rỗng bỏ đi đều sai |
| 04/11 + zero_guard + abstain khi intent bất đồng | 0.308 | 262 câu bất đồng ≈ 50% đúng |
| v9 gốc (`29ce13a` + fallback + M1 + zero_guard) | 0.262 | 516 đúng / 254 sai |
| v9 bỏ 132 fix-kept | 0.286 | fix-kept: 54 đúng / 78 sai (41%) |
| v9 bỏ 84 fix-kept, giữ lại 48 lượt đầu | 0.270 | nhóm 48: 16/32; nhóm 84: 38/46 |
| 0.286 + thay 212 câu bị đẩy khỏi fast bằng đáp án fast cũ | 0.284 | trung tính → bộ chọn intent chặt **không** phải nguyên nhân |
| **0.286 + bỏ 141 pure-code không trùng run 04/11** | **0.337** | 141 câu: 45 đúng / 96 sai; cả file ≈ 417 đúng / 80 sai / 503 abstain (precision 84%) |

Verifier 4B: trên public v9 trả `fix` 343 lần, `ok` 41 lần. Trên dev M0b, độ đúng theo verdict gần như như nhau: ok 4/5, repaired 10/15, fix-kept 5/8, unreviewed 4/5. → 4B không có giá trị phân loại; chỉ quyết định khi nào sinh lại.

Code path v9 (log public): lượt code đầu chạy ra đáp án chỉ 49% (runtime error 39%, static 11%); prompt code median ~19k token (max 32.7k, có tràn context); plan ~31 s/câu vô ích; trung bình 79 s/câu.

Rà model (05/11): không có model ≤5.3B nào rõ ràng tốt hơn Qwen3.5-4B cho tiếng Việt (Gemma-4-E4B thực tế 8.0B → vượt trần 15B; Nemotron-3-Nano-4B chỉ tiếng Anh, license NVIDIA; Ministral-3 không liệt kê tiếng Việt; Qwen3.6 không có bản ≤9B). Giữ Qwen3.5-9B làm coder. **Không đổi model**; đổi vai trò.

## 3. Thiết kế v10 (code path)

Fast path giữ nguyên như v9. Chỉ thay `_code_path` khi bật cờ `--code_vote` (mặc định tắt để giữ test cũ).

```
probe (giữ nguyên, 1 lần)
→ sinh K chương trình (mặc định K=4) từ 9B
→ chuẩn hoá + kiểm tĩnh + chạy sandbox từng chương trình (song song, timeout như cũ)
→ chương trình lỗi: sửa 1 lần, gom thành một batch (feedback = repair_feedback như hiện tại)
→ gom các đáp án chạy được thành cụm bằng same_answer()
→ cụm lớn nhất có ≥ MIN_VOTES (mặc định 2) phiếu và lớn hơn hẳn cụm thứ hai → trả lời; ngược lại abstain
→ zero_guard: đáp án 0/rỗng cần ≥3 phiếu (thay cho yêu cầu verifier ok)
```

Chi tiết bắt buộc:

1. **Bỏ stage `plan`** khỏi code path khi `--code_vote` (không gọi model, không đưa `compute_plan` vào payload). Không xoá module.
2. **Sinh K mẫu với độ đa dạng.** Hai cách, đo cả hai trên train (mục 4):
   - (a) một request vLLM với `n=K`, `temperature≈0.7, top_p 0.95`, `seed` cố định theo câu hỏi (vd. hash id) → prefill dùng chung prefix, rẻ;
   - (b) K request với **biến thể prompt** (vd. có/không ví dụ `examples_for`, thinking bật/tắt, thứ tự context khác). Bằng chứng 0.337 đến từ 2 lần sinh với **prompt khác nhau** (04/11 vs v9), nên đa dạng prompt có thể quan trọng hơn sampling.
   `LocalLLM.complete` hiện chỉ trả 1 chuỗi, `temperature 0, seed 0` (`datamate/llm.py:150`) → thêm hàm `complete_n(...)` trả list, ghi `llm_info` từng mẫu. Giữ code cũ không đổi khi cờ tắt.
3. **4B**: chỉ được gọi ở hai chỗ (`_review` → stage `verify` và `intent_verify`). Với `--code_vote` không gọi `verify`. Thêm cờ `--no_verifier` (hệ thống **chỉ dùng 9B**): khi rule-intent và LLM-intent bất đồng, không hỏi 4B mà tính đáp án của cả hai intent rồi cho vào cuộc bỏ phiếu cùng K chương trình (mỗi intent là 1 phiếu, giống M1); intent nào nằm trong cụm thắng thì phát hành, không cụm nào đủ phiếu thì abstain. Lý do: trên public, các câu 4B chọn intent khi bất đồng chỉ đúng ≈50% (0.304 → 0.308 khi bỏ hết), và verifier code không phân loại được (mục 2) → 4B không đóng góp đo được. Hiệu chỉnh trên train so `--no_verifier` với bản giữ 4B; nếu tương đương thì bỏ 4B.
4. **Log đủ để làm biến thể offline**: `log['code_vote'] = {'k':K, 'programs':[{code_hash, attempt, answer|None, error_kind}], 'clusters':[{answer, votes, members}], 'decision':'release'|'abstain', 'reason'}`. Mọi tham số ngưỡng phải tái áp được từ log mà không chạy lại model.
5. **Fast path làm phiếu**: nếu câu đi `fast+code` (hard/suspicious) thì đáp án fast tính là 1 phiếu độc lập. Không đổi luật phát hành của fast path thuần.
6. **Ngân sách thời gian**: giữ `time_budget` 300 s/câu. Hết giờ thì quyết định trên các chương trình đã chạy (không raise). Đo s/câu; mục tiêu ≤ v9 (79 s/câu ở profile g4) vì bỏ plan (~31 s) và verify (~13 s).
7. Sửa nhỏ kèm theo (độc lập, có test): `equivalent()` so `unit` sau khi bỏ dấu (11 câu public bất đồng giả 'cay' vs 'cây').

Tests (CPU, mock LLM trả nhiều mẫu cố định):
- 2/4 trùng, 2 lỗi → release; 2 vs 2 → abstain; 1 mẫu chạy được → abstain; 0 chương trình chạy được → abstain;
- 0/rỗng 2 phiếu → abstain, 3 phiếu → release;
- cờ tắt → hành vi v9 y nguyên (toàn bộ test cũ pass);
- log `code_vote` tái tạo đúng quyết định với ngưỡng khác (hàm thuần `decide(clusters, min_votes, zero_min_votes)`).

## 4. Hiệu chỉnh trên train trước khi chạy public (bắt buộc)

Dev 100 câu đã từng chọn sai hướng (fallback: dev +0.08, public −0.024). Dùng tập lớn hơn có gold:

- Tập: `data_raw/train` (3000 câu, 30 doanh nghiệp). Lấy ~300 câu code-path, **không trùng** `khoa/samples100_v2`, rải đều doanh nghiệp. Chọn câu bằng router của chính hệ thống (câu không đi fast), không chọn theo gold.
- Chạy một lần với K=6 (để mô phỏng K=2..6 offline từ cùng log) cho cả cách (a) và (b) nếu đủ thời gian GPU; một cấu hình là đủ nếu thiếu.
- Báo cáo bảng: precision và PA theo (K, MIN_VOTES, cách đa dạng), độ đúng theo số phiếu (2,3,4…), tỉ lệ abstain, s/câu. So với v9 policy trên cùng câu.
- Chọn cấu hình bằng PA trên train; ưu tiên precision của nhóm 2 phiếu > 60% (dưới 50% thì nâng MIN_VOTES).
- Không đọc gold trong inference; evaluator chạy sau.

## 5. Chạy public và đọc kết quả

- Chạy public1000 bằng `colab_g4.ipynb` (profile g4) với `--code_vote` + cấu hình đã chọn, `repair_policy` không còn ý nghĩa trong code path.
- `tools/public_variants.py`: thêm biến thể theo ngưỡng (`vote_min2`, `vote_min3`, `vote_zero3`…) tính lại từ `log['code_vote']`. Nộp tối đa 2–3 file; mỗi cặp file khác nhau ở đúng một nhóm câu để đọc được (Δ×1000 = sai−đúng của nhóm đổi).
- Ngưỡng chấp nhận: base v10 ≥ 0.33. Nếu < 0.31 → dừng, phân tích log trước khi đổi tiếp (không đoán).

## 6. Bàn giao (Docker, 2×RTX 5090)

- Profile 2×5090: nếu `--no_verifier` đạt, mỗi card chạy một bản 9B (gấp đôi throughput cho K mẫu); nếu không, giữ 9B + 4B như cũ. Chỉ một bản 9B cũng được: dồn VRAM của 4B cho KV/concurrency của 9B. **Phải xác nhận với ban tổ chức** rằng 2 bản cùng weights tính 9.65B; chưa xác nhận thì giữ 9B + 4B (14.31B).
- Đo thời gian cho ~500 câu / 6 h và độ lặp lại (|ΔPA| ≤ 0.03 giữa 2 lần chạy): sampling có `seed` cố định theo câu; kiểm tra lại vì batch khác nhau có thể đổi output vLLM.
- Lịch đề xuất: 06–07/11 cài đặt + test CPU; 07–08/11 hiệu chỉnh train; 08–09/11 public1000 + nộp; 09–11/11 Docker 2×5090 + kiểm lặp lại; ~11/11 nộp solution 1; còn 1 lần dự phòng trước 16/11.

## 6b. Fine-tune và ngân sách tham số (sau khi v10 chạy ổn; chưa làm trước mục 4–5)

Ưu tiên theo đòn bẩy:
1. **9B sinh code — rejection-sampling SFT (RFT)**: dùng chính log hiệu chỉnh/datagen trên train (K mẫu/câu, đã chạy sandbox), giữ chương trình có đáp án khớp gold làm mẫu SFT (LoRA, merge vào weights trước khi đóng Docker). Mục tiêu đo được: tỉ lệ lượt đầu chạy ra đáp án (hiện 49%) và độ đúng mỗi mẫu → nhiều câu đạt ≥2 phiếu. Tuỳ chọn: cặp đúng/sai cùng câu cho DPO/ORPO.
2. **9B intent (fast path)**: SFT JSON intent từ câu train mà `metric_run(intent)` khớp gold → tăng độ phủ fast path.
3. Không fine-tune để "tự tin/abstain": bỏ phiếu đã làm việc đó.

Điều kiện: chia train **theo doanh nghiệp** (giữ ~6 doanh nghiệp làm eval, không train); không dùng `samples100_v2` để train; so cùng cấu hình bỏ phiếu trước/sau fine-tune. Kiểm độ đa dạng mẫu sau RFT (RFT có thể làm K mẫu giống nhau → tín hiệu đồng thuận yếu đi). Prompt code ~19k token → rút context trước khi train để giảm chi phí.

Ngân sách ~5.3B còn dư (9B = 9.65B / trần 15B) không phải "phí": PA mới là mục tiêu. Dùng có ích nhất, theo thứ tự đo trên train:
- **Giữ Qwen3.5-4B làm người bỏ phiếu thứ hai** (sinh chương trình, không chấm): lỗi khác model thì ít tương quan hơn → đồng thuận đáng tin hơn. Đo precision của cụm có phiếu 4B vs cụm chỉ 9B; không có lợi thì bỏ 4B và dồn GPU cho 9B.
- Tăng tốc decode (speculative/MTP nếu vLLM hỗ trợ cho Qwen3.5) để tăng K trong cùng thời gian — kiểm khả năng trước, tham số draft model (nếu có) tính vào trần.
- Không đổi sang model 12–14B: chưa có bằng chứng tốt hơn Qwen3.5-9B.

## 7. Việc portal rẻ có thể làm ngay (không cần GPU, tuỳ quota)

Cùng logic "trùng với lần sinh độc lập", từ file 0.337:
- Khôi phục 23 câu fix-kept của v9 mà **trùng** đáp án run 04/11 → đo precision của đồng thuận trên nhóm 4B nói "fix". Dự đoán: tăng.
- Áp cùng luật cho `fast+code` (v9 path `fast+code` có đáp án code khác run cũ).
Mỗi file một nhóm, ghi manifest + `portal_result.json` như các thư mục `submit_public_v9/diagnostic_*`. Các file này chỉ để đo, không phải solution.

## 8. Ràng buộc giữ nguyên

Không đọc gold khi inference; không logic theo ID câu/doanh nghiệp; điểm portal chỉ dùng ở mức nhóm/chính sách; không sửa `data_raw/` hay README gốc; tổng tham số ≤ 15B; Docker offline; không commit/push khi người dùng chưa yêu cầu; key chỉ trong `khoa/remote/.state`.

## 9. File liên quan

- Agent: `datamate/agent.py` (`_code_path`, `same_answer`, `zero_like`), `datamate/llm.py` (`LocalLLM.complete`), `run.py`, `colab_public_workflow.py` (cờ CLI phải truyền qua cả hai).
- Builders chẩn đoán: `tools/build_v9_fix_kept_variant.py`, `tools/build_v9_restore_first_kept.py`, `tools/build_v9_restore_old_fast.py`, `tools/build_v9_agreement_filter.py`.
- Run: `results/public1000_20261104_043027_524594` (04/11), `results/public1000_g4_20261105_103654_087587` (v9). Phân tích: `analysis/public1000_g4_20261105_103654_087587.md` (mục 9).
- Ghi chú lỗi tài liệu cũ: "compute-plan 47/48 validated" của M0b là sai (57/57 unavailable), đã sửa trong M0_COLAB/PLAN_V8_PUBLIC/HANDOFF_V9.
