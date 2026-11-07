# Review kế hoạch `PLAN_9B_4B_CODE_PATH_REVIEW.md` — Claude, 2026-11-05

> **Cập nhật 2026-11-05:** M0 và M0b đã chạy; v8 (verifier không chặn) + M1 (code làm trọng tài khi intent không đồng thuận) + zero_guard đã vào source. Thứ tự và việc tiếp theo hiện hành ở [PLAN_V8_PUBLIC.md](PLAN_V8_PUBLIC.md) mục 7; giai đoạn/ngày bên dưới vẫn đúng về khung (Docker 5090 trước ~12/11, fine-tune verifier ưu tiên 1 vì 4B `fix` không phân biệt được đúng/sai).

Kết luận ngắn: **phân tích kỹ thuật trong kế hoạch phần lớn đúng, nhưng thứ tự ưu tiên sai so với bằng chứng và thời gian còn lại.** Còn 11 ngày tới hạn Docker 16/11; repo chưa có Dockerfile, chưa chạy trên 2×5090. Hai release (generalization + v7 planning assets) đã chồng lên nhau mà **chưa có điểm model nào**. Không nên xây thêm kiến trúc (requirements 4B, provenance đầy đủ, typed executor) trước khi đo v7.

## 1. Findings theo mức độ

### F1 — Nghiêm trọng: kế hoạch nhắm vào phần nhỏ hơn của lỗi

Public1000 (PA 0.286, suy ra ≈557 đúng/271 sai): 702/828 câu trả lời đến từ metric/fast; dù cả 126 câu code đều sai thì fast vẫn có **≥145 câu sai** ([analysis/public1000](analysis/public1000_20261104_043027_524594.md) §2). Một câu sai → abstain đáng +0.001, sai → đúng +0.002; 262 câu fast phát hành khi hai intent **không đồng thuận**. Kế hoạch §1 lại loại fast path khỏi phạm vi ("không mở rộng phạm vi sửa fast path"). Các guard fast trong GENERALIZATION_RELEASE chưa được đo. **Đo và siết fast path là đòn bẩy PA lớn nhất**, phải đứng trước mọi hạng mục code-path.

### F2 — Nghiêm trọng: v7 đổi policy verify mà chưa đo, có thể làm code path gần như toàn abstain

Source hiện hành [agent.py:149-157](datamate/agent.py#L149-L157):
- Repair phải được verify lại và chỉ nhận khi `ok` với confidence > 0.5.
- `max_calls=1`; nếu review không hợp lệ thì `unreviewed`, và cả câu abstain.

Dữ liệu lịch sử:
- Public: 4B trả `ok` 20/258 lần (7.8%); 110/126 câu trả lời code là bản repair không verify lại.
- H200 train100: replay trên điểm cuối cho thấy verify → repair (không verify lại) net **+18**, so với "fix → abstain" net +7 ([NEXT_FIXES.md](NEXT_FIXES.md) §4).

Policy v7 gần với "phải được 4B duyệt" hơn, tức gần nhánh +7. Kế hoạch §2 nhắc chuyện này như một sửa lỗi ("đã được review lại"), nhưng **đây là thay đổi PA chưa đo, có rủi ro cao**. Cần đo ngay bằng replay và trên samples100_v2.

### F3 — Nghiêm trọng: `validate_claim_checks` biến lỗi format của 4B thành abstain

[compute_plan.py:139-161](datamate/compute_plan.py#L139-L161) raise khi:
- số claim hoặc thứ tự claim lệch so với plan;
- có ref không tồn tại;
- claim `supported` không kèm ref.

Một lỗi cú pháp nhỏ của 4B (ví dụ bỏ một step, trích `E9`) là đủ để mất câu trả lời: chỉ có 1 lần gọi, không retry (F2).

Budget cũng không khớp: verify có `max_tokens` 896 + reasoning 512 = 1408 ([llm.py:15](datamate/llm.py#L15), [agent.py:413](datamate/agent.py#L413)), trong khi plan cho tới 12 step × claim. Kế hoạch §4.5 đã thấy chuyện budget nhưng chưa thấy hệ quả abstain. Đề xuất:
- Khi claim không hợp lệ, **hạ cấp xuống verdict toàn cục**: bỏ claim, giữ verdict/issues. Không abstain.
- Giới hạn chỉ kiểm claim cho ≤4 step trọng yếu (join/filter/aggregate/output).
- Đo tỷ lệ `unreviewed` trước khi tin vào claim schema.

### F4 — Cao: thiếu lịch và hạng mục giao nộp

Kế hoạch không có lịch. Các hạng mục bắt buộc của luật hoàn toàn vắng mặt:
- Docker offline có weights;
- chạy trên 2×RTX 5090 32 GB: Blackwell, CUDA ≥ 12.8. Profile hiện tại đặt cả hai model trên một GPU A100/H200, nên phải làm lại profile mỗi model một card;
- thời gian thực cho ~500 câu trong 6 giờ, tính cả load model;
- tất định |ΔPA| ≤ 0.03 khi BTC chạy lại;
- tối đa 2 lần nộp solution.

Public A100 mất 13.9 s/câu với concurrency 6, nên ngân sách 40 s/câu còn dư. Nhưng v7 thêm plan call và verify lần hai, nên phải đo lại. **Cần khóa source trước khoảng 12/11** để còn 3–4 ngày cho Docker, chạy 5090 và hai lần chạy kiểm tất định.

### F5 — Trung bình: phần provenance (4.2) đúng, nhưng chỉ cần sửa tối thiểu

Đã xác nhận [compute_plan.py:118-130](datamate/compute_plan.py#L118-L130): audit được ghép theo `tool == primitive`, nên hai lần `safe_sum` cùng nhận chung một danh sách audit, và `supported` thực chất chỉ có nghĩa là contract đã pass. Với pandas tự do không thể dựng provenance tới mức tập dòng. Đủ dùng là:
- wrapper ghi `call_seq`, dòng code gọi (lấy `f_lineno` của frame gọi), số dòng in/out, key/cột;
- ghép step ↔ call theo thứ tự xuất hiện. Nếu có nhiều call cùng primitive mà không ghép 1:1 được thì đánh `ambiguous`, không ghi `supported`;
- đổi tên trạng thái thành `contract_passed`.

Mức theo step/dataset (B đầy đủ) chỉ khả thi trong typed executor; nên hoãn.

### F6 — Trung bình: 4B requirements độc lập (A) có thể tốn nhiều hơn lợi

4B là interpreter yếu hơn 9B. Thêm một call trên cùng GPU làm tăng latency (verify p50 đã 49 s trên public). Nếu requirements sai thì sinh thêm false-fix. Các lỗi public có bằng chứng — số kỳ, năm, thứ tự, list hay number, unsupported metric — **phần lớn kiểm được bằng CPU, tất định**:
- `parse_time_expr` / `sop.classify` cho ra số kỳ và năm;
- so số phần tử output với số kỳ;
- so type output với dạng câu hỏi.

Đề xuất làm một **request skeleton tất định** chung cho fast và code (kỳ, năm, số phần tử, type, entity mentions), dùng làm hard check trước khi phát hành. Nếu thử 4B requirements thì chỉ làm trong replay, và chỉ nối online khi replay cho thấy giảm sai mà không tăng abstain.

### F7 — Trung bình: không thể tách lợi ích 4B bằng ablation e2e trên 100 câu

Với n = 100, sai số chuẩn của PA khoảng 0.08. Chênh 0.03–0.05 giữa các cấu hình A–E là không phát hiện được, cộng thêm nhiễu sampling: 20 câu đổi kết quả giữa hai run H200. Vì vậy:
- Dùng **so sánh cặp trên candidate cố định** (replay, có thể dùng McNemar) cho quyết định về verifier.
- Chỉ dùng e2e cho thay đổi lớn và cho điểm cuối.
- Train không có holdout theo doanh nghiệp (30/30 doanh nghiệp đã thấy). `samples100_v2` là câu mới nhưng doanh nghiệp cũ. Public (14 doanh nghiệp mới, 5 lần nộp/ngày) là tín hiệu ngoài phân phối duy nhất.
- Nên cho phép dùng **điểm tổng** public để chọn giữa ≤2–3 policy đã định trước. Rủi ro overfit với 1000 câu và vài lần nộp là thấp. Không dùng gì ở mức từng câu.

### F8 — Thấp: P3 typed executor và P6 fine-tune không vừa thời gian

- Executor: hoãn, ngoài phạm vi trước 16/11.
- Fine-tune 4B: hiện chỉ có khoảng 130 candidate đã có nhãn (40 + 48 + … từ các run H200). Muốn có vài nghìn hard negative thì phải sinh candidate trên 3000 câu train: khoảng 12 giờ A100, cộng train, cộng tích hợp. **Người dùng đã chọn: tối ưu flow trước, fine-tune sau** — xem Giai đoạn 2 ở mục 3: sinh dữ liệu song song từ 07/11, ưu tiên 9B `intent` (silver label rẻ) trước 4B verifier.

### F9 — Thấp: các thay đổi khác của v7 cũng chưa đo

- Code A chuyển sang non-thinking. Public dùng thinking cho mọi lượt code. Có thể làm giảm độ đúng lượt đầu, nhưng giảm thời gian.
- `compute-plan` thay debt binder; public cho thấy 0 debt dispatch trên 35 câu debt.

Mỗi thay đổi cần có cờ bật/tắt (feature flag) để ablation nhanh trên replay hoặc samples100_v2.

## 2. Trả lời các câu hỏi §9

1. **4B requirements:** chủ yếu thêm một interpreter yếu và thêm chi phí. Thu hẹp thành skeleton tất định bằng CPU (F6). 4B chỉ làm trong replay.
2. **Provenance:** call_seq, dòng gọi, số dòng in/out, ghép theo thứ tự, `ambiguous` khi không ghép 1:1 (F5). Mức theo step/dataset chỉ khả thi trong executor.
3. **Nhầm lẫn giữa contract và ngữ nghĩa:**
   - `evidence_bundle.status='supported'` thực chất là contract pass;
   - `validate_claim_checks` chỉ kiểm ID tồn tại, không kiểm ID đó có liên quan tới claim;
   - đồng thuận rules và LLM trong fast path bị coi như đúng nghĩa, trong khi ví dụ voucher ở public cho thấy hai bên cùng sai dấu.
4. **Ưu tiên:** targeted checks trước, executor không làm. Phạm vi tối thiểu: skeleton output/kỳ/năm (F6), cùng các check sẵn có về cardinality của join và dải ngày.
5. **Uncertainty / giữ A:** chưa đủ rõ. Đề xuất đo trên replay H200: khi repair không cho đáp án và phản đối của 4B không có claim `contradicted` kèm bằng chứng thì **giữ lại A**. Ở run H200 có 6 câu đúng mất đáp án theo đúng kiểu này. Ngược lại, có `contradicted` kèm ref thì abstain.
6. **Budget:** 2 lượt code và 300 s là đủ; mức trung bình 40 s/câu trên 5090 phải đo. Bỏ hoặc gộp trước: verify lần hai (F2), và claim cho mọi step (F3). Claim schema với 12 step trong 1408 token là không thực tế.
7. **Holdout:** không tách được lợi ích 4B bằng e2e trên 100 câu (F7). Dùng so sánh cặp trên replay; điểm cuối lấy từ public.
8. **Dữ liệu fine-tune:** không đủ. Hoãn (F8).
9. **Phương án:** xem mục 3.

## 3. Phương án khuyến nghị

### Quyết định của người dùng (2026-11-05)

Tối ưu điểm của flow **trước**, sau đó fine-tune. Fine-tune vẫn nằm trong vòng này, nên tối ưu flow phải khóa sớm (**09/11**) để còn thời gian cho fine-tune và Docker. Thứ tự mục tiêu: các sửa nhỏ có PA đo được, không thêm kiến trúc mới.

### Giai đoạn 1 — tối ưu flow: 05–09/11

Sắp theo lợi ích PA / công sức. Mỗi mục có cờ bật/tắt; đo bằng so sánh cặp trên replay hoặc samples100_v2 trước khi giữ.

| Ngày | Việc | Điều kiện giữ / đi tiếp |
|---|---|---|
| 05–06 | **M0 đo v7.** Chạy samples100_v2 trên Colab A100 với 3 cấu hình bật/tắt bằng cờ: v7 nguyên trạng; v7 + repair không cần verify lại (policy cũ); v7 + code A thinking. Ghi đủ: tỷ lệ `unreviewed`, ok/fix, raw A, repair, final, latency | Chọn policy có PA cao hơn ở so sánh cặp. Nếu `unreviewed` > 5% thì làm M2 ngay |
| 06–07 | **M1 fast path.** Request skeleton tất định làm hard check (số kỳ, năm, list hay number, type). Selector không được chọn candidate mà chính review của nó báo lỗi. Phát hành fast khi intent không đồng thuận chỉ sau khi qua skeleton, nếu không thì chuyển sang code | Synthetic nhiều ngành, 0 hồi quy trên samples100 |
| 06–07 | **M2 verify bền vững.** Claim không hợp lệ thì hạ xuống verdict toàn cục; chỉ kiểm claim cho ≤4 step; đếm truncation | `unreviewed` < 2% |
| 07–08 | **M3** giữ A khi phản đối không có bằng chứng (Q5); provenance tối thiểu (F5) chỉ khi M3 cần | Replay H200: không tăng số candidate sai được giữ |
| 08–09 | Public1000 với cấu hình tốt nhất (1–2 lần nộp, so với 0.286). Chạy cùng source 2 lần trên samples100_v2 để đo nhiễu | Đây là **baseline flow đóng băng** cho fine-tune. |ΔPA| ≤ 0.03 giữa hai run |

Không làm trong giai đoạn này: 4B requirements online, candidate B, typed executor.

### Giai đoạn 2 — fine-tune: chuẩn bị song song từ 07/11, train 09–13/11

Dữ liệu là nút thắt, nên **bắt đầu sinh dữ liệu ngay khi policy M0 đã chốt**, không chờ hết giai đoạn 1.

- **Chia tập trước:** loại các câu trong samples100 và samples100_v2 (dev/regression) ra khỏi dữ liệu train. Chia phần còn lại theo doanh nghiệp (ví dụ 24 train / 6 dev). Ghi manifest split.
- **Mục tiêu nên ưu tiên theo F1** (fast path là nơi mất nhiều điểm nhất):
  1. **9B stage `intent`** — silver label lấy rẻ: với mỗi câu train, các intent ứng viên (rules, LLM, biến thể) nào mà `metric_run` cho ra đúng gold thì là nhãn dương; "unsupported" là nhãn khi không intent nào khớp. Phần lớn là CPU sau một lượt sinh.
  2. **4B verifier / selector** — nhãn từ candidate thật đã chấm gold; cần hard negative (sai grain, mẫu số, kỳ, năm, đơn vị). Chỉ làm nếu M0 cho thấy verifier là nút thắt.
  3. **9B stage code** (RFT: giữ lời giải đúng) — tốn GPU nhất; làm cuối nếu còn thời gian.
- LoRA trên đúng checkpoint hiện có (không thêm model, giữ 14.31B ≤ 15B). Merge vào weights trước khi đóng Docker để vLLM không cần adapter runtime.
- Điều kiện nhận: tốt hơn baseline flow đóng băng trên dev theo doanh nghiệp **và** samples100_v2 **và** một lần nộp public. Không đạt thì nộp baseline flow.
- Code train phải nộp kèm Docker (luật), nên viết script train tái lập được ngay từ đầu.

### Giai đoạn 3 — giao nộp: 13–16/11

Dockerfile offline có weights (đã merge LoRA nếu có); profile 2×5090 (9B một card, 4B một card); đo thời gian 500 câu (< 5 giờ tính cả load); chạy tất định 2 lần; nộp. **Bắt đầu thử build Docker và profile 5090 sớm hơn nếu có máy (song song giai đoạn 1–2)**, vì đây là rủi ro không làm lại được sau 16/11.

### Nguyên tắc giữ nguyên từ kế hoạch Codex (đồng ý)

- Không có luật theo ID.
- Không đọc gold khi inference.
- Mỗi run có snapshot source/config.
- Phân biệt "contract pass" với "đúng nghĩa".
- Các phần về CRITIC, self-correct và LEVER trong §3 đúng về hướng, nhưng không phải lý do để thêm call trong vòng này.
