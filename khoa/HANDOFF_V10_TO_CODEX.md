# Bàn giao cho Codex — v10 (2026-11-06, Claude)

Đọc file này **trước** mọi tài liệu khác. Thiết kế chi tiết của luồng bỏ phiếu nằm ở [PLAN_V10_VOTE.md](PLAN_V10_VOTE.md); cách chạy Colab ở [V10_A100_TEST.md](V10_A100_TEST.md). Hạn nộp solution **16/11 23:59** (tối đa 2 lần nộp solution, 5 lần nộp public/ngày). Chưa commit/push gì; không commit khi người dùng chưa yêu cầu.

## 1. Trạng thái ngắn

- Mốc public tốt nhất: **0.337**, nhưng đây là **file ghép từ 2 run** (04/11 + v9), không phải đầu ra của một hệ thống. Mục tiêu: một hệ thống duy nhất đạt ≥ 0.337 online.
- Source hiện tại = v9 + code path bỏ phiếu theo route (`--code_vote --code_vote_strategy routes`, Codex viết, Claude sửa 3 vấn đề) + **4 bản sửa dữ liệu/intent** tìm bằng chuỗi nộp public (mục 3). **280/280 test CPU pass.**
- Gói Colab hiện hành: **`khoa/drive_upload_v10_fix/khoa`**. Các gói `drive_upload_v10_routes_100_final` và `drive_upload_v10_routes_calib` là bản cũ, không dùng.
- Người dùng **tạm dừng nộp public**; đang (hoặc sắp) chạy `colab_v10_100.ipynb` trên A100.

## 2. Mọi phép đo public (điểm do người dùng báo; số đúng/sai suy từ PA = (đúng − sai)/1000)

| File | PA | Suy ra |
|---|---:|---|
| Run 04/11 base (policy verify) | 0.286 | |
| 04/11 + zero_guard | 0.304 | 18 câu 0/rỗng bỏ đi đều sai |
| 04/11 + zero_guard + abstain khi 2 intent bất đồng | 0.308 | nhóm 262 câu ≈ 50% đúng |
| v9 gốc (fallback + M1 + zero_guard) | 0.262 | |
| v9 bỏ 132 fix-kept | 0.286 | fix-kept 54/78 (41%) |
| v9 bỏ 84, giữ 48 lượt đầu | 0.270 | 48: 16/32; 84: 38/46 |
| 0.286 + 212 câu bị đẩy khỏi fast thay bằng đáp án fast cũ | 0.284 | trung tính → bộ chọn intent chặt **không** phải nguyên nhân |
| **0.286 + bỏ 141 pure-code không trùng run 04/11** | **0.337** | 141 câu: 45/96 (32%) → đồng thuận giữa 2 lần sinh code là tín hiệu mạnh |
| Chỉ fast path (412 câu) | 0.286 | 349/63 (85%); phần không-fast của file 0.337: 68/17 |
| Fast, chỉ revenue (195) | 0.113 | 154/41 (79%); các metric fast khác 195/22 (90%) |
| Revenue thuần, không lọc (100) | 0.052 | 76/24; revenue có lọc/so sánh 78/17 |
| Revenue thuần, tháng/quý dương lịch (41) | 0.021 | 31/10; kỳ tương đối 45/14 → lỗi không theo mốc thời gian |
| Revenue thuần dev_001–006 (50) | 0.046 | 48/2; dev_007–014: 28/22 |

Mỗi file có `diagnostic_manifest.json` + `portal_result.json` trong `submit_public_v9/diagnostic_*`.

Kết luận đã chốt: 4B verifier gần như không phân loại được đúng/sai (public: `fix` 343 lần, `ok` 41; dev: ok/repaired/fix-kept/unreviewed đều ~60–80%); compute plan chưa từng hợp lệ (0/588 public, 0/57 dev — dòng "47/48 validated" cũ là ghi sai, đã sửa); policy `fallback` có hại trên public.

## 3. Đã sửa ngày 06/11 (Claude)

### 3a. Bốn lỗi dữ liệu/intent — giải thích **toàn bộ** lỗi revenue đo được

Tính lại 100 câu revenue thuần bằng code mới: nửa dev_007–014 đổi **đúng 19** đáp án, cộng 3 câu viết tắt = 22 = số sai suy từ portal; nửa dev_001–006 đổi **0**, 2 câu viết tắt = 2 câu sai. Tất cả là luật cách ghi chung, không theo ID:

| Lỗi | Nơi gặp | File sửa |
|---|---|---|
| Dòng không có số lượng "Voucher", "Dùng n điểm", "Phí ship" (giảm giá cả đơn, phí giao) bị tính là dòng hàng | dev_013 (8 câu) | `datamate/semantic.py`: `ADJUSTMENT_ROW`, bỏ khỏi `lines`, giữ ở `views.adjustments`, `report['adjustment_rows']`. "Phí phục vụ" vẫn là dòng doanh thu |
| Ghi chú nợ "khách trả hết rồi" bị hiểu là trả hàng | dev_008 (7) | `datamate/cleaning.py`: `_PAYMENT_TRA` — "trả hết/tiền/trước/nợ/đủ/thiếu/200k…" là thanh toán |
| "khách mang trả" không được nhận là trả hàng | dev_011 (3), dev_014 (1) | `cleaning._RETURN` thêm "mang tra" |
| 9B normalize biến "đh" thành "doanh thu"/"điện thoại"; "cất hàng", "đánh hàng về" (nhập hàng) bị đọc là doanh thu | 5 câu | `datamate/shorthand.py` `expand_shorthand`, gọi đầu `Agent.solve` trước mọi parser/model; log giữ câu gốc + `question_expanded` |

Kiểm trên toàn bộ giá trị text của 30 doanh nghiệp train: không giá trị nào đổi trạng thái, không dòng nào bị bỏ. Test: `tests/test_public_data_fixes.py`. Các sửa này cũng ảnh hưởng metric khác của dev_008/011/013/014 (số đơn, AOV, top…).

### 3b. Ba vấn đề review của bản routes (Codex viết)

1. **Song song**: 3 route sinh cùng lúc, các slot lỗi sửa cùng lúc (`Agent._map_vote_jobs`), mỗi lần sửa cap `--code_vote_repair_cap` (mặc định 90 s). Bản hybrid trước mất 239 s/câu code-vote, nhiều câu chạm trần 300 s. `--code_vote_sequential` giữ cách cũ.
2. **Fast path giữ luật v9** dưới `--code_vote`; luật chặt của Codex (fast "khó" cần code xác nhận) nằm sau `--code_vote_fast_strict`.
3. **Tập hiệu chỉnh** `khoa/calib300_code`: 300 câu train router luật đưa vào code path, không trùng samples100/samples100_v2, đủ 30 doanh nghiệp (`tools/build_calibration_split.py`), notebook `colab_v10_calib300.ipynb`.

Nhỏ: so `unit` bỏ dấu đổi cả `đ`→`d`.

### 3c. Đánh giá phương pháp (đối chiếu tài liệu)

Bỏ phiếu theo kết quả chạy = MBR-exec (Shi et al., EMNLP 2022); 3 route khác nhau ≈ bộ sinh của CHASE-SQL (ICLR 2025); dùng mức đồng thuận để abstain ≈ semantic entropy (Nature 2024). Cảnh báo: thêm lượt gọi để bỏ phiếu có thể **hại** ở câu khó (Chen et al., NeurIPS 2024) → ngưỡng chọn trên dev chưa chắc đúng trên public; CHASE-SQL cho thấy bộ chọn huấn luyện riêng tốt hơn bỏ phiếu đa số → vai trò hợp lý cho 4B sau này là bộ chọn fine-tune, không phải verifier.

Không đổi model normalize: chỉ 24/412 đáp án fast phụ thuộc câu đã normalize; chuẩn hoá tiếng Việt chuyên dụng (ViLexNorm, EACL 2024) cũng chỉ giảm 57.7% lỗi. Ưu tiên từ điển viết tắt cố định + chặn bản normalize đổi nghĩa.

## 4. Việc tiếp theo cho Codex (theo thứ tự)

1. **Đọc kết quả run dev100** (`results/v10_routes_100_<ts>`): `evaluation.json`, `code_vote_analysis.json`. Kiểm: s/câu code-vote (mục tiêu ≪ 239 s, ít câu chạm 300 s), số chương trình chạy được theo route, lỗi static của route SQL, precision theo số phiếu. samples100_v2 là train nên các lỗi dữ liệu ở mục 3a gần như không xuất hiện ở đây.
2. **Chạy `colab_v10_calib300.ipynb`** (≈2–3 h A100) nếu được phép. Quyết định ngưỡng: precision cụm thắng **2 phiếu từ 2 route khác nhau** (`vote_count_outcomes["2"]`) ≥ 60% → `min_votes=2`; dưới → `min_votes=3`.
3. **Dựng lại file public không cần GPU**: tính lại toàn bộ đáp án fast path của v9 bằng views/metrics đã sửa (`metric_run` với `selected_intent` trong log, Periods + calendar public), câu có `expand_shorthand` thay đổi → abstain (hoặc giữ nếu intent sau khi mở rộng vẫn là fast); ghép với phần code của file 0.337. Ghi manifest + so số câu đổi. Kỳ vọng ≈ +0.04 so với 0.337. **Chỉ nộp khi người dùng đồng ý.**
4. **Mở rộng `shorthand.py`**: gom viết tắt trong câu hỏi train + public (bnhiu, dthu, hqua, th, sp, nv, kh…), chỉ thêm dạng một nghĩa trong ngữ cảnh cửa hàng; mỗi dạng có test; kiểm không đổi câu train ngoài dự kiến.
5. **Kiểm normalize offline** từ log v9: liệt kê bản viết lại làm mất/đổi danh từ chính (mất "đơn hàng", thêm "doanh thu" không có ở câu gốc…); thêm luật chặn giống luật chặn đổi số trong `Agent._normalize`.
6. **Public1000 v10** (`colab_g4.ipynb` hoặc A100) với cấu hình đã chọn; `tools/public_variants.py` thêm biến thể ngưỡng từ `log['code_vote']`; nộp tối đa 2–3 file, mỗi cặp khác đúng một nhóm câu.
7. **Docker 2×RTX 5090 + kiểm lặp lại** (|ΔPA| ≤ 0.03), ~500 câu/6 h; hỏi ban tổ chức cách tính tham số nếu chạy 2 bản 9B. Nộp solution 1 khoảng 11–12/11, giữ 1 lần dự phòng.
8. Fine-tune (mục 6b PLAN_V10_VOTE) chỉ khi còn thời gian.

## 5. Cờ CLI mới (run.py và colab_public_workflow.py)

`--code_vote --code_vote_k 3 --code_vote_min 2 --code_vote_zero_min 3 --code_vote_strategy routes --code_vote_min_families 2` (cấu hình notebook), cùng `--code_vote_sequential`, `--code_vote_repair_cap 90`, `--code_vote_fast_strict`, `--no_verifier`. `expand_shorthand` và các sửa dữ liệu luôn bật.

## 6. Ràng buộc

Không đọc gold khi inference; không logic theo ID câu/doanh nghiệp; điểm portal chỉ dùng ở mức nhóm/chính sách; không sửa `data_raw/` hay README gốc; tổng tham số ≤ 15B (9B 9.65B + 4B 4.66B = 14.31B); Docker offline; không commit/push khi chưa được yêu cầu; key chỉ trong `khoa/remote/.state`.

## 7. Bản đồ file

- Agent: `datamate/agent.py` (`_code_vote_path`, `_map_vote_jobs`, `decide_code_vote`, `cluster_vote_answers`, `_fast_path`, `solve`), `datamate/llm.py` (`complete_n`), `datamate/semantic.py`, `datamate/cleaning.py`, `datamate/shorthand.py`, `datamate/metrics.py` (`equivalent`).
- CLI: `run.py`, `colab_public_workflow.py`. Notebook: `colab_v10_100.ipynb`, `colab_v10_calib300.ipynb` (sinh bởi `tools/build_v10_test_notebook.py`). Gói: `build_drive_upload.py`.
- Tests: `tests/test_code_vote.py`, `tests/test_public_data_fixes.py`, `tests/test_fast_path.py`.
- Phân tích: `tools/analyze_code_vote.py`, `tools/public_variants.py`, các builder `tools/build_v9_*.py`, `tools/build_calibration_split.py`.
- Run: `results/public1000_20261104_043027_524594` (04/11), `results/public1000_g4_20261105_103654_087587` (v9), `results/v10_100_20261105_175628_241717` (hybrid dev100: 63/7/30, PA 0.56; 2 phiếu cùng prompt chỉ 38% đúng).
