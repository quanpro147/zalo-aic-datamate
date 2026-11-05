# Kế hoạch cải thiện phối hợp 9B–4B và code path — đề nghị Claude phản biện

Ngày viết: **2026-11-05, GMT+7**.

Trạng thái: **đề xuất để đánh giá, chưa triển khai**. File này không thay thế các báo cáo lịch sử và không công bố một release mới. Người dùng yêu cầu ghi lại kế hoạch để Claude đánh giá trước khi quyết định thực hiện.

## 1. Mục tiêu và nguyên tắc quyết định

Cải thiện Penalized Accuracy (PA), độ tin cậy của code path và thời gian chạy với hai checkpoint hiện có: **Qwen3.5-9B + Qwen3.5-4B**.

Giả thuyết trung tâm: 9B tập trung diễn giải nghiệp vụ và sinh chương trình; 4B kiểm những điều kiện cụ thể; CPU thực thi và đo bằng chứng. Giá trị của 4B phải được chứng minh bằng ablation, không mặc định thêm model sẽ tốt hơn.

Ưu tiên phản hồi kiểm chứng được thay cho nhận xét chung `ok/fix`. Chưa có bằng chứng trực tiếp từ các nguồn bên dưới rằng đúng cặp Qwen3.5-9B/4B đạt hiệu quả trên bài toán DataMate; việc áp dụng là giả thuyết kỹ thuật cần đo.

Ràng buộc cho phương án đầu:

- Giữ checkpoint, BF16, GPU profile, KV, workers, context và prefill hiện có.
- Giữ deadline 300 giây/câu và budget toàn inference 19800 giây ở workflow public hiện hành. Không tăng số lượt code mặc định quá hai; mọi thử nghiệm khác phải là một cấu hình riêng được báo cáo rõ.
- Inference không đọc gold. Chỉ evaluator/scorer offline đọc đáp án train sau khi sinh kết quả.
- Không thêm luật theo question ID/business ID; không phát triển bằng nhãn hoặc ví dụ đáp án public/private.
- Không tự khởi động GPU/remote, upload, nộp portal, commit/push hoặc thay package v7 trong bước đánh giá kế hoạch.
- Fast path có thể giữ làm đối chứng; không mở rộng phạm vi sửa fast path trước khi có thiết kế riêng. Phải kiểm tra ảnh hưởng gián tiếp qua nhánh `fast+code`.

## 2. Baseline thực tế trong repo

Đọc source trước, sau đó dùng tài liệu để đối chiếu. Nhiều banner trong STATUS/HANDOFF là lịch sử và mâu thuẫn với cập nhật phía trên.

Các file chính:

- [datamate/agent.py](datamate/agent.py): routing, code attempts, review và fast/code arbitration.
- [datamate/compute_plan.py](datamate/compute_plan.py): plan, evidence bundle, claim validator.
- [datamate/verifier_context.py](datamate/verifier_context.py): packet, CPU facts, helper traces.
- [datamate/verified_tools.py](datamate/verified_tools.py), [datamate/tool_specs.py](datamate/tool_specs.py): primitive và contract.
- [datamate/contracts.py](datamate/contracts.py), [datamate/llm.py](datamate/llm.py), [datamate/prompts.py](datamate/prompts.py): wire schema, token budgets, prompt.
- [PLANNING_ASSETS.md](PLANNING_ASSETS.md): source v7 sau planning assets.
- [analysis/h200_verifier_context100_20261104.md](analysis/h200_verifier_context100_20261104.md), [analysis/public1000_20261104_043027_524594.md](analysis/public1000_20261104_043027_524594.md): phép đo của source cũ.

Flow code hiện hành:

```text
manifest cache → optional probe → 9B compute plan
→ 9B code A → static check/sandbox/evidence → 4B verify
→ nếu cần: 9B repair B → static check/sandbox/evidence → 4B verify
→ nhận candidate được duyệt hoặc abstain
```

Plan lỗi không chặn general code fallback. Code A non-thinking; repair bật thinking khi được cấu hình. Bản sửa hiện tại đã được review lại; nhận định “repair chưa được verify” chỉ áp dụng baseline cũ.

Khi rà ở phiên này, các file agent/llm/prompts/contracts/verifier_context/compute_plan/verified_tools trong `drive_upload_v7/khoa` khớp source tương ứng. Không coi điều đó là bảo đảm các thay đổi tương lai vẫn khớp package.

Bằng chứng đã có và giới hạn:

- V7 planning assets: tài liệu ghi **223/223 CPU tests**, synthetic mock100 không lỗi; **chưa có model/GPU score của source này**. CPU/mock xác nhận plumbing và contract đã test, không xác nhận hiểu nghiệp vụ.
- Run verifier-context cũ: `ok` precision 80%; false-fix trên candidate đúng 18/26 = 69.231%. Trong 18 candidate đúng bị fix, repair có 6 mất answer và 1 thành sai. Không gán các tỷ lệ này cho v7.
- Trên cùng tập lịch sử có verify, policy verify→repair có net benefit cao hơn bỏ verifier theo replay đã báo cáo ở [NEXT_FIXES.md](NEXT_FIXES.md). Vì vậy tỷ lệ fix cao không đủ để kết luận bỏ 4B tốt hơn.
- Public baseline cũ PA 0.286 có nhiều execution failures và 110/126 phản hồi cuối của code path là repaired theo policy cũ. Public không có gold nên không biết chính xác precision từng path hoặc false-fix public.

## 3. Nguồn nghiên cứu và phần có thể áp dụng

Chỉ dùng nguồn tác giả/bài báo/implementation chính thức. Không chuyển mức tăng benchmark của họ thành dự đoán PA của repo.

| Nguồn | Phương pháp có bằng chứng trong bài | Cách áp dụng dự kiến và giới hạn |
|---|---|---|
| [LEVER, ICML 2023](https://arxiv.org/abs/2302.08468), [code](https://github.com/niansong1996/lever) | Huấn luyện verifier từ câu hỏi, chương trình và kết quả thực thi; rerank candidate | Dùng execution-grounded verification; fine-tune 4B là nhánh sau. Prompt-only 4B không tương đương learned verifier của bài. |
| [CRITIC, ICLR 2024](https://arxiv.org/abs/2305.11738) | Lấy phản hồi từ công cụ rồi critique/refine output | Cho CPU đo điều kiện nghi vấn trước khi yêu cầu 9B sửa. Tool feedback cũng cần đúng tiền đề nghiệp vụ. |
| [CHASE-SQL, ICLR 2025](https://arxiv.org/html/2410.01943v1) | Sinh candidate bằng nhiều chiến lược, sửa query, dùng trained pairwise selector | Chỉ thử candidate khác phương pháp có điều kiện. Không mặc định hai chương trình hoặc majority vote sẽ tốt hơn. Bài dùng cấu hình/model/compute khác repo. |
| [AlphaCodium](https://arxiv.org/abs/2401.08500), [code](https://github.com/Codium-ai/AlphaCodium) | Luồng sinh code nhiều bước quanh test và sửa theo kết quả test | Chuyển nguyên tắc sang assertions/invariants có tiền đề rõ. Table QA thường thiếu oracle; test do model sinh có thể sai. |
| [Chain-of-Verification](https://arxiv.org/abs/2309.11495) | Tách câu kiểm chứng và trả lời độc lập để giảm ảnh hưởng của draft | Thử 4B trích điều kiện trước khi thấy code/answer 9B. Đây là suy rộng sang table QA, chưa được bài gốc chứng minh. |
| [Large Language Models Cannot Self-Correct Reasoning Yet, ICLR 2024](https://arxiv.org/abs/2310.01798) | Trong các thí nghiệm reasoning, tự sửa thiếu external feedback có thể không tốt hơn hoặc làm giảm chất lượng | Không dùng “hãy nghĩ lại” làm nền tảng repair. Kết quả không chứng minh mọi model hoặc mọi hình thức tự sửa đều thất bại. |

## 4. Những điểm yếu cụ thể cần kiểm chứng/sửa

### 4.1. Plan và code cùng mang cách hiểu của 9B

Code đúng theo plan chưa chứng minh plan đúng theo câu hỏi. Phải kiểm riêng **độ bao phủ yêu cầu** và **độ đúng thực thi**. Checklist độc lập của 4B cũng là một giả thuyết, không trở thành gold mới.

### 4.2. Evidence chưa gắn với đúng call và đúng tập dòng

`evidence_bundle()` hiện tìm audit bằng tên primitive. Hai step cùng `safe_sum` có thể được ghép với cùng danh sách audit, dù một step tính tử số và step kia tính mẫu số. Trạng thái bundle `supported` ở đây chỉ nói named contract passed, chưa chứng minh phép tính cụ thể.

`validate_claim_checks()` kiểm ID tồn tại và một số consistency constraints, chưa xác minh đầy đủ evidence có liên quan và đủ sức chứng minh claim. Dòng code `L<n>` chứng minh có câu lệnh, không tự chứng minh dữ liệu được chọn đúng.

### 4.3. Code tự do làm giảm khả năng kiểm bằng CPU

Pandas trực tiếp không tự phát trace đầy đủ cho từng filter/join/aggregate. Facts về key, số dòng, date range có ích nhưng không đủ xác nhận toàn bộ câu hỏi. Key unique là bằng chứng cấu trúc, không tự xác lập nghĩa nghiệp vụ.

### 4.4. Cần phân biệt lỗi thật với thiếu bằng chứng

4B hiện có verdict toàn cục `ok/fix`; claim có `unverified` nhưng policy uncertainty chưa được đo tốt. Không nên ép uncertainty thành lỗi, cũng không nhận câu trả lời chỉ vì chưa chứng minh được nó sai.

### 4.5. Thời gian và kích thước output phải khớp contract

Plan tối đa 12 steps kéo theo tối đa 12 claim checks. Cần đo token thực tế và truncation thay vì dùng budget cố định từ review ngắn trước đây.

Chú ý khi audit: source `STAGE_TOKENS['verify']=896` và agent truyền reasoning budget 512; công thức client cộng hai số khi thinking bật, thành **max_tokens 1408** trước context clamp. Một số tài liệu nói tổng 896 là không khớp source hiện tại. Cần log cả request budget, response usage và finish_reason; không tự coi budget là số token đã dùng.

## 5. Kiến trúc đề xuất để thử nghiệm

```text
câu hỏi + runtime metadata
  ├─ 9B: plan/bindings và chương trình
  └─ 4B: yêu cầu kiểm độc lập, chưa thấy plan/code/answer 9B
                  ↓
        local validation + CPU execution
                  ↓
        evidence gắn với step/call/dataset
                  ↓
        đối chiếu request coverage và execution
                  ↓
        accept / targeted repair / unresolved→abstain
```

### A. Request requirements độc lập

4B trích một packet ngắn: metric/measure, grain, thời gian, filters, numerator/denominator, output shape/order và căn cứ rule/README. Trường không rõ phải ghi unknown, không suy đoán filler.

- 4B chỉ thấy câu gốc, metadata liên quan và rule runtime, chưa thấy đáp án/code/plan của 9B.
- Các literal ngày, bảng/cột, source reference phải qua validator; không ép checklist chứa mapping khi chưa đủ dữ liệu.
- Có thể chạy cùng lúc với 9B khi benchmark chứng minh có lợi; hai model cùng A100 vẫn tranh tài nguyên nên không coi song song là miễn phí.
- Thử thay/thống nhất một bước hiện có thay vì luôn cộng thêm call. Replay offline được dùng để đo trước khi nối online.
- Unknown hoặc bất đồng không tự suy ra `unanswerable`; yêu cầu probe có giới hạn hoặc chuyển general code.

Ví dụ synthetic: “Tỷ trọng doanh thu nhóm A trong tổng doanh thu tháng trước?” cần kiểm cùng khoảng ngày, cùng chính sách đơn hợp lệ, tử số nhóm A, mẫu số toàn cửa hàng và type percent. Hai bên cùng bằng một số không chứng minh đã giữ đúng các điều kiện đó.

### B. Evidence có provenance theo lần gọi

Trace tối thiểu dự kiến: `step_id`, `call_id`, `input_dataset_id`, `output_dataset_id`, primitive/version, cột/key, filter/period, input/output rows và kết quả đo. Dataset ID là dấu vết runtime, không cần hash toàn bộ DataFrame mỗi lần.

- Liên kết step/call do executor hoặc wrapper kiểm soát; code tự ghi một label không đủ tạo trusted evidence.
- Hỗ trợ nhiều call cùng primitive, branches và repeated calls; audit cũ không được nhận nhầm cho candidate mới.
- Tách `contract_passed`, `request_condition_supported`, `unverified`, `contradicted` về nghĩa; không dùng một nhãn pass cho cả bốn.
- Giữ bản dữ liệu gốc để đo độc lập; code không sửa được evidence đã sinh trước execution.

### C. CPU checks có điều kiện áp dụng

Ưu tiên: cardinality/coverage của join; row counts trước/sau filter; khoảng ngày và cutoff; measure/units; tử số/mẫu số; output type, số kỳ và thứ tự.

Ví dụ: join 120 orders thành 362 detail rows **chưa phải lỗi**. Nếu sau join cộng `order_total` lặp theo detail thì mới có lỗi theo grain đã xác lập. Feedback phải chỉ ra thao tác, tiền đề và phép đo liên quan.

Invariants chỉ áp dụng khi đủ tiền đề. Ví dụ không mặc định mọi tỷ trọng nằm 0–100% khi dữ liệu có giá trị âm; không mặc định mọi join phải giữ nguyên số dòng. Phép thử đảo thứ tự dòng chỉ dùng cho phép tính không phụ thuộc thứ tự; tie-breaking phải theo contract cụ thể.

4B có thể đề nghị một phép kiểm trong whitelist; CPU thực thi. Giới hạn một vòng kiểm bổ sung ban đầu, có deadline; không mở vòng tool tự do.

### D. Thực thi plan cho một tập thao tác nhỏ

Thử chuyển từ advisory plan sang executor có typed operations: filter, join, derive giới hạn, group, aggregate, sort, limit, format.

- 9B vẫn chịu trách nhiệm chọn nghiệp vụ/bindings; executor chịu trách nhiệm thực thi contract và trace.
- Không thực thi chuỗi biểu thức tùy ý bằng `eval` để giả làm typed executor.
- Chỉ nhận plan diễn đạt đủ yêu cầu; unsupported/mapping uncertain chuyển Python, không ép metric gần nghĩa.
- Đây là hạng mục lớn hơn instrumentation, nên chỉ làm một lát nhỏ sau khi evidence/replay cho thấy đáng đầu tư.
- Có đối chứng cùng yêu cầu giữa executor và Python/SQL trên synthetic fixtures. Executor đúng không chứng minh bindings đúng.

### E. Repair hoặc candidate B theo nguyên nhân

| Tình trạng A | Hành động thử nghiệm |
|---|---|
| Extraction/static/runtime error | Repair với traceback, schema/API thật; không tốn verifier cho chương trình chưa có answer hợp lệ |
| Sai semantics có phép đo/căn cứ cụ thể | Repair đúng điều kiện, rồi chạy lại check và review |
| Chạy được nhưng bất định nghiệp vụ quan trọng | Probe/đối chứng có giới hạn; có thể dùng lượt code thứ hai cho lời giải khác phương pháp nếu còn budget |
| Có đủ support theo policy đã được đo | Kết thúc sớm |
| Hết deadline hoặc vẫn chưa giải quyết điều kiện trọng yếu | Abstain |

Không bật candidate B cho mọi câu. Khi B được dùng làm lời giải độc lập, prompt sinh B không chứa code/đáp án A; cùng nhìn dữ liệu/rule vẫn có thể tạo lỗi tương quan. Agreement chỉ là tín hiệu bổ sung.

Lưu A và B cùng trace/review. Nếu B lỗi, không tự phục hồi A đã có contradiction chưa giải quyết. Chỉ phục hồi khi lý do bác A đã được kiểm và gỡ bỏ bằng căn cứ cụ thể; nếu không thì abstain.

Trong `fast+code`, `independent_answer` hiện được truyền nhưng chưa dùng trong `_code_path`. Không tự coi đây là bug cần đưa fast answer vào prompt sinh code: việc che answer có thể bảo vệ tính độc lập. Nếu cần arbitration thì so sánh sau execution trong packet riêng; đó là một ablation riêng.

### F. Verifier học từ candidate thực tế — nhánh tùy chọn sau

Chỉ cân nhắc fine-tune 4B khi replay cho thấy bottleneck nằm ở nhận diện lỗi/selection và có đủ candidate train.

- Sinh candidate 9B trên train; evaluator offline gán nhãn; fine-tune chính checkpoint 4B, không cộng một model inference mới.
- Cần hard negatives: sai grain, mẫu số, filter, năm, đơn vị; không chỉ lỗi syntax.
- Một answer sai chưa chỉ ra step nào sai. Không tự gán claim labels chi tiết từ nhãn answer; dùng synthetic có oracle hoặc annotation đã kiểm.
- Chia train/dev/holdout theo doanh nghiệp trước; mọi candidate/repair từ cùng câu và doanh nghiệp ở cùng split. Kiểm tra trùng template để giảm leakage.
- Confidence tự báo cáo không được coi là xác suất đúng. Chỉ chọn threshold trên dev sau calibration; đóng băng trước holdout.

## 6. Thứ tự thực hiện và cổng nghiệm thu

| Giai đoạn | Deliverable | Điều kiện đi tiếp |
|---|---|---|
| P0 — baseline/measurement | Snapshot source/config/input; tập fixed candidates; scorer và metrics đủ phân biệt raw A, review, repair, final | Tái lập baseline lịch sử ở mức artifact có sẵn; ghi rõ dữ liệu nào là dev đã xem. Chưa có GPU thì không tuyên bố model acceptance |
| P1 — provenance | Step/call/dataset evidence và validator liên quan | Tests chặn nhầm audit giữa hai sums/candidates/datasets; instrumentation không đổi đáp án chương trình; overhead được đo |
| P2 — targeted checks | CPU checks và feedback có căn cứ; thử requirements độc lập ở replay | Đo false-fix, phát hiện lỗi, invalid/truncated review và chi phí; không chỉ số JSON hợp schema |
| P3 — executor nhỏ | Một tập thao tác có typed semantics, fallback rõ | Đúng trên synthetic oracle có schema/row order/status/date variations; không mất unsupported scope |
| P4 — adaptive second attempt | Repair/B dispatch, preservation và deadline reservation | Không quá hai code attempts mặc định; có thời gian cho execute/final check; không phát hành candidate bị contradiction chưa giải quyết |
| P5 — model ablation | Báo cáo frozen holdout, PA/latency/coverage | Chỉ chọn policy có lợi ích được đo trong cùng ngân sách; nếu không đạt, giữ baseline và ghi kết quả âm |
| P6 — tùy chọn fine-tune | Candidate dataset, split manifest, tuned 4B | Cải thiện trên holdout sạch và full workflow; không lấy training loss hoặc seen regression score làm acceptance |

P1–P2 ưu tiên trước P3. Có thể dừng ở thay đổi nhỏ nếu đã đủ lợi ích; không bắt buộc xây toàn bộ kiến trúc rồi mới đo.

## 7. Thiết kế đánh giá

Tách hai phép đo:

1. **Fixed-candidate replay:** giữ nguyên question/code/execution, thay verifier/check policy. Đo khả năng phân biệt và lỗi format. Không dùng repair lịch sử để giả lập chất lượng repair dưới feedback mới.
2. **End-to-end:** sinh và sửa code thật dưới cùng ngân sách. Đo tác dụng lên đáp án cuối và thời gian toàn workflow.

Các cấu hình tối thiểu, chạy lần lượt để kiểm soát chi phí:

- A: cùng routing/code generation baseline, code candidate hợp lệ không qua 4B semantic verifier; vẫn giữ static/runtime/output checks. Gọi rõ đây là đối chứng **bỏ code verifier**, không phải hệ thống hoàn toàn 9B-only nếu fast selector vẫn dùng 4B.
- B: v7 nguyên trạng.
- C: B + sửa provenance + targeted CPU feedback.
- D: C + requirements độc lập, có tối ưu lại call/budget.
- E: executor nhỏ hoặc adaptive B, thử từng thay đổi riêng trước khi ghép.

Candidate replay phải có cả candidate đúng và sai; báo cáo tỷ lệ nền. Synthetic có oracle kiểm coverage và contract; cần holdout train chưa dùng phát triển để đo model. `samples100` là regression đã xem. `samples100_v2` không trùng câu chưa đủ chứng minh độc lập nếu vẫn cùng doanh nghiệp hoặc đã dùng để chọn policy.

Metrics bắt buộc:

- Final đúng/sai/abstain và PA; type/nhóm nghiệp vụ/path counts.
- Raw A correct, wrong→correct, correct→wrong, correct→abstain sau repair.
- Verifier accept precision, false-fix trên candidate đúng, recall lỗi, uncertainty và invalid/truncated rates; ghi rõ mẫu số.
- Request-condition coverage và evidence thiếu/sai liên kết; primitive usage không được đồng nhất với correctness.
- Nếu có A/B: oracle best-of-two để đo potential và actual selection để đo bottleneck. Oracle chỉ là upper bound offline.
- p50/p95 latency, deadline hits, stage/token usage, tổng inference/setup; đo lại khi 4B thêm workload trên cùng GPU.
- Kiểm lặp cùng source/config/input và ghi disagreement/PA variation; seed cố định không bảo đảm tuyệt đối deterministic GPU execution.

Chọn policy bằng dev, đánh giá holdout sau khi đóng băng. Báo cáo uncertainty bằng bootstrap theo doanh nghiệp nếu đủ số nhóm; mẫu nhỏ phải công bố giới hạn. Không đặt một mức tăng PA chắc chắn trước khi có baseline phù hợp, không chọn policy bằng public leaderboard.

## 8. Chính sách thời gian và phát hành

- Dùng deadline chung; reserve execute/final check/serialization trước khi gọi generation tiếp. Timeout mỗi stage phụ thuộc thời gian còn lại, không chỉ cap cố định.
- Benchmark budget requirements/checks/claim output trên packet thật; giới hạn số điều kiện trọng yếu hoặc dùng schema gọn, không âm thầm bỏ điều kiện để vừa token.
- Tối ưu thay thế/gộp call trước khi thêm call. Cache chỉ theo business metadata/source khi hợp lệ; yêu cầu riêng từng câu không được tái dùng sai.
- Mỗi thử nghiệm dùng run mới, source/config hashes, feature flags và output riêng. Không resume output qua schema/policy đổi.
- Chỉ đóng gói source mới sau khi có kết quả nghiệm thu tương ứng; ghi rõ CPU-only hoặc model-tested. Giữ v7 làm baseline để đối chiếu.

## 9. Yêu cầu Claude phản biện

Đây là yêu cầu **review kế hoạch**, chưa phải lệnh triển khai. Đọc source liên quan và chỉ ra điều nào sai/thừa/thiếu với bằng chứng file/function; phân biệt kết luận từ source, từ model run cũ và giả thuyết mới.

Các câu hỏi cần trả lời:

1. Vai trò requirements độc lập của 4B có thực sự giảm anchoring, hay tạo thêm interpreter yếu và chi phí? Có thể thu hẹp hoặc thay một call sẵn có thế nào?
2. P1 provenance cần mức instrumentation nào để đáng tin khi code pandas tự do? Phần nào chỉ khả thi trong typed executor?
3. Có bước nào đang nhầm “contract pass” với “đúng nghĩa câu hỏi”, hoặc “không thấy lỗi” với “đủ support” không?
4. Nên ưu tiên targeted checks hay executor nhỏ để giảm lỗi thực thi nhanh nhất? Phạm vi tối thiểu có thể nghiệm thu là gì?
5. Policy uncertainty, preservation A và chọn repair/B đã đủ rõ để không làm tăng false accept/abstain chưa?
6. Hai code attempts và 300 giây có đủ cho flow? Call nào nên bỏ/gộp trước? Claim schema/token budget có thực tế không?
7. Holdout và ablation có tách được lợi ích 4B khỏi thay đổi generator, routing và thêm compute không?
8. Dữ liệu hiện có đủ để học verifier không? Đề xuất trì hoãn fine-tune nếu chi phí/leakage lớn hơn lợi ích.
9. Đề xuất một phương án tối thiểu, một phương án mở rộng và điều kiện dừng cho từng phương án. Không mặc định phải triển khai toàn bộ kế hoạch.

Đầu ra review mong muốn: findings ưu tiên theo mức độ, đề xuất giữ/bỏ/sửa cho P0–P6, kiến trúc cuối được khuyến nghị và kế hoạch đo ngắn gọn. Không sửa inference, dữ liệu, package hoặc chạy GPU chỉ để đánh giá tài liệu này.
