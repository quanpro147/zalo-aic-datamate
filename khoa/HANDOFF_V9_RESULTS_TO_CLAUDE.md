# Bàn giao Claude — v9 G4, ba điểm portal và việc tiếp theo

> **ĐỌC TRƯỚC NHẤT — 2026-11-06 (Claude): [HANDOFF_V10_TO_CODEX.md](HANDOFF_V10_TO_CODEX.md).** Tổng hợp mọi phép đo public (0.337 là file ghép), 4 bản sửa dữ liệu/intent giải thích toàn bộ lỗi revenue, 3 bản sửa routes, gói `drive_upload_v10_fix`, việc tiếp theo theo thứ tự. Các khối bên dưới là lịch sử.

> **Đã có kế hoạch mới thay mục 7 bên dưới: [PLAN_V10_VOTE.md](PLAN_V10_VOTE.md)** (portal 0.284 bác giả thuyết bộ chọn intent; 0.337 xác nhận bỏ phiếu giữa các lần sinh code độc lập).

Cập nhật **2026-11-05**. Đọc file này trước các banner cũ trong HANDOFF/STATUS/PLAN_V8_PUBLIC. Người dùng yêu cầu tổng hợp để chuyển sang Claude làm tiếp. Đợt này chỉ phân tích và tạo biến thể từ log; **chưa sửa policy inference**, chưa chạy model mới, chưa commit/push.

## 1. Kết luận cần mang sang phiên mới

- Public v9 gốc: **0.262**. Bỏ 132 pure-code final fix-kept: **0.286**. Khôi phục riêng 48 đáp án lượt đầu: **0.270**.
- Suy từ điểm tổng: nhóm 48 có **16 đúng/32 sai**; nhóm 84 có **38 đúng/46 sai**. Cả hai nhóm đều đóng góp âm trong run này. Không cần thêm lần nộp để đo nhóm 84.
- Đây là kết quả ablation trên đáp án đã sinh, không phải kết quả chạy lại model với một policy online mới. Không suy ra nhãn từng câu và không mở rộng kết luận cho mọi verdict fix.
- **588/588 compute plan đều unavailable**, trên M0b dev cũng vậy, 57/57 unavailable (con số "47/48 validated" trong M0_COLAB là ghi sai, đã sửa). Đây là lỗi vận hành cần điều tra trước khi tiếp tục thêm kiến trúc hoặc fine-tune.
- Best của riêng run v9 là 0.286; mốc public tốt nhất được ghi trong tài liệu cũ vẫn **0.308**, là biến thể `fast_agree` của run ngày 04/11, không phải source v9.

## 2. File và điểm đã nộp

Điểm đều do người dùng báo, chưa xác nhận độc lập qua portal. SHA256 local đã kiểm khớp artifacts.

| Bản | Đường dẫn từ repo root | PA | Đúng / Sai / Abstain suy ra |
|---|---|---:|---|
| V9 gốc | `submit_public_v9/submission.jsonl` | 0.262 | 516 / 254 / 230 |
| Bỏ cả 132 final fix-kept | `submit_public_v9/diagnostic_no_fix_kept/submission_no_fix_kept.jsonl` | **0.286** | 462 / 176 / 362 |
| Khôi phục riêng 48 lượt đầu | `submit_public_v9/diagnostic_restore_first_kept/submission_restore_first_kept.jsonl` | 0.270 | 478 / 208 / 314 |

Giả định để suy số lượng: portal chấm toàn bộ **1000 câu**, PA=(đúng−sai)/1000, abstain=0. Unanswerable là phản hồi tham gia đúng/sai. Nếu portal chấm subset hoặc dùng cách tính khác, phải tính lại; không coi các số suy ra là nhãn câu.

SHA256 tương ứng:

```text
V9 gốc:       c7d0ed159fa66ff5e139c26dc96c40da2e61330a28972fe9db06ae4adcef4c6b
Bỏ 132:       3f73643367dedd882f6684473c48d1e7007da329e18c89caf3a0ab67fb9016f7
Khôi phục 48: 4cc66f7aaeee13300bca8f1888909613fabb31d66b35089e878f2ad4372b1dbb
```

Các file đủ 1000 IDs, đúng thứ tự và payload hợp lệ. Baseline v9 và file 0.286 được giữ nguyên. `variants/submission_base.jsonl` có cùng JSON records với v9 gốc nhưng khác checksum vì khoảng trắng serialization.

## 3. Hai nhóm chẩn đoán được định nghĩa thế nào?

Chỉ xét đáp án cuối khác abstain, `log.path == 'code'`, accepted candidate có `review.verdict == 'fix'` và `review.kept_after` khác rỗng. Không chọn bằng nội dung câu, tên doanh nghiệp, ID hoặc gold.

| Nhóm | Cơ chế | Đúng | Sai | Precision | Net điểm câu |
|---|---|---:|---:|---:|---:|
| 48, candidate attempt=1 | Giữ đáp án lượt đầu vì lượt hai không thực thi ra answer hợp lệ | 16 | 32 | 33.33% | −16 |
| 84, candidate attempt=2 | Lượt hai ra answer nhưng bị review fix, đã hết lượt sinh | 38 | 46 | 45.24% | −8 |
| Tổng 132 | Final fix-kept pure code | 54 | 78 | 40.91% | −24 |

Phép suy:

```text
Bỏ 132: sai − đúng = (0.286−0.262)×1000 = 24
Khôi phục 48: đúng − sai = (0.270−0.286)×1000 = −16
→ 48: đúng=16, sai=32
→ 84: đúng=54−16=38, sai=78−32=46
```

Lưu ý nhãn `kept_after='repair did not produce an executed answer'` gây hiểu nhầm: nhóm 84 không có một attempt sau candidate này bị crash; đây đã là lượt code cuối. Nếu sửa logging, phân biệt rõ hai trường hợp.

48 câu giữ lượt đầu: lượt hai có **12 generation timeout, 31 execution error, 5 static errors**. Chưa biết độ đúng theo từng nguyên nhân nhỏ này và không cần nộp thêm để truy nhãn câu.

## 4. Run thực tế và bằng chứng log

Đã tải đủ về local:

`khoa/results/public1000_g4_20261105_103654_087587/`

Có `logs/` đủ 1000 câu, `debug_summary.json`, `debug_bundle.zip`, `public_run_snapshot.json`, `notebook_config.json`, `run_status.json`, `public_workflow_status.json`, `server_logs/`, working/final submission và manifests.

- Snapshot khớp toàn bộ file source được liệt kê tại thời điểm phân tích.
- Profile **g4**, 12 workers/inflight/sequences, context32768; KV9B/4B=16/6 GiB; GPU device_limit48 GiB. Không gán profile này cho máy chấm 2×5090.
- Agent config: **repair_policy=fallback, first_code_thinking=false, fast_disagree=code, zero_guard=true**.
- Inference **10179.366 s** (~2h49m39s); workflow **10562.183 s** (~2h56m02s), completed.
- Infrastructure failures=0; cleanup ghi coder/verifier stopped. Không quy lỗi model request/context thành GPU infrastructure failure.

| Path v9 | Tổng | Có phản hồi khác abstain | Abstain |
|---|---:|---:|---:|
| fast | 412 | 412 | 0 |
| fast+code | 63 | 44 | 19 |
| code | 525 | 314 | 211 |

314 pure-code responses: **25 ok, 138 repaired, 132 fix-kept, 19 unreviewed**. Sau khi bỏ 132 còn 182 pure-code responses. Chưa có PA riêng cho 25/138/19 hoặc fast path; không áp một blanket guard cho mọi nhóm từ kết quả trên.

M1 có **27 câu**: same_answer2, corroborated_llm5, corroborated_rules1, no_code10, code_conflict9. Các variants `disagree_release_fast`/`code` chỉ thêm 19/9 đáp án. Từ baseline0.262, ngay cả tất cả đúng thì tối đa0.281/0.271. Không có điểm portal của hai bản này trong hội thoại.

## 5. Lỗi kỹ thuật cần ưu tiên

### Compute plan: 0 validated trên 588

| Nhóm lỗi loại trừ nhau | Số lần |
|---|---:|
| Validation | 383 |
| Truncated output | 135 |
| Context overflow | 69 |
| Timeout | 1 |

Các lỗi lặp nổi bật: `primitive only allowed for checked_tool steps` và `output source is unavailable`. Cần xem raw response, schema, validator và prompt cùng nhau. Không tự nới validator để gọi plan valid khi semantics vẫn sai. Review có claim_checks không chứng minh có validated plan; validator trả sớm khi plan unavailable.

### Request errors và context

- Code generation timeout: **40 events**.
- Model call context overflow: **73 events** = 69 plan + 4 code. **4 question errors cuối** là context HTTP400.
- Không cộng số event thành số câu unique hoặc suy tất cả events này đều gây final abstain.
- Debug có static/tool contract failures và lỗi date/API; dùng logs để phân loại nguyên nhân, không biến ID public thành điều kiện inference.

### Biến thể fast_agree có giới hạn logging

Trong source hiện hành, nhánh M1 trả về trước khi gán `fast_independent_intents_agree=False`; tool `public_variants.py::fast_disagree` yêu cầu trường này `is False`. Vì vậy base/fast_agree trùng không chứng minh mọi fast output đã có intent agreement. Sửa phép đo/log trước khi dùng biến thể này để kết luận.

## 6. Bối cảnh và tài liệu đã cũ

- [PLAN_V8_PUBLIC.md](PLAN_V8_PUBLIC.md) ghi “chưa có điểm public” và dự đoán sàn0.31/kỳ vọng0.33–0.40: **đã bị số đo v9 thay thế**. Không dùng các dự đoán đó làm kết quả thực tế.
- [M0_COLAB.md](M0_COLAB.md): v7 dev58/1/41 PA0.57; v8_fallback dev75/10/15 PA0.65, plan47/48 valid. Cùng doanh nghiệp train, không là holdout độc lập. Model/candidate/profile khác nên so với public không phải ablation cô lập.
- [REVIEW_PLAN_9B_4B.md](REVIEW_PLAN_9B_4B.md): người dùng đã chọn tối ưu flow trước, fine-tune sau; giữ tiến độ Docker/offline/2×5090 trong kế hoạch.
- [PLAN_9B_4B_CODE_PATH_REVIEW.md](PLAN_9B_4B_CODE_PATH_REVIEW.md): đề xuất nghiên cứu, chưa được triển khai toàn bộ. Không khởi động typed executor/4B requirements chỉ vì tài liệu có ghi.

## 7. Đề nghị việc tiếp theo cho Claude

Đây là khuyến nghị để Claude đánh giá và thực hiện theo yêu cầu tiếp theo của người dùng; bản bàn giao này không tự triển khai.

1. **Chốt cách xử lý final fix-kept:** bằng chứng hiện ủng hộ abstain cả hai nhóm pure code, nhưng giữ dưới feature flag để đo. Xác định rõ nhánh candidate attempt1/attempt2, giữ nguyên repaired/unreviewed/fast+code để không trộn thay đổi. Test policy bằng synthetic/mocked execution; không hard-code 132 IDs.
2. **Điều tra plan trước khi sửa:** đối chiếu raw plans public với M0b/dev, tìm lỗi contract/schema/prompt và phần context dư. Nếu sửa, test trên synthetic/dev; nếu vẫn không có lợi thì thử tắt plan. Không thay valid thành permissive để tăng counter.
3. **Ablation nhỏ trên dev:** plan off so với plan đã sửa, cùng checkpoint/profile/budget/policy. Đo first-answer correctness, repair, execution errors, valid/truncated plan, context/timeout, latency và PA. Một mức tăng nhỏ trên 100 câu đã xem không đủ kết luận tổng quát hóa.
4. **Khắc phục rẻ:** context budgeting trước request, date/API compatibility, logging M1 và lý do giữ candidate. Chỉ nhận thay đổi có test đúng lỗi; không thêm luật dựa câu/doanh nghiệp public.
5. Sau đó mới quyết định có đáng chạy public1000 tiếp hoặc sinh dữ liệu fine-tune. Không nộp thêm chỉ để xác nhận lại nhóm 84. Không tự đoán còn bao nhiêu quota portal trong ngày.
6. Giữ kế hoạch giao nộp Docker offline, weights, profile 2×5090 và kiểm tất định; đối chiếu tài liệu cuộc thi đang có khi triển khai. Chưa chạy xác minh 5090 trong đợt này.

Không khẳng định review mọi bản sửa hoặc bỏ verifier hoàn toàn sẽ tốt hơn. 0.286 là điểm file biến thể, chưa phải model acceptance của source đã sửa.

## 8. Artifacts tái tạo và phạm vi thay đổi

- [Báo cáo chi tiết run](analysis/public1000_g4_20261105_103654_087587.md).
- Builder bỏ132: `tools/build_v9_fix_kept_variant.py`.
- Builder khôi phục48: `tools/build_v9_restore_first_kept.py`.
- Mỗi thư mục diagnostic có `diagnostic_manifest.json` (IDs, rule, hashes, formula) và `portal_result.json` (điểm người dùng báo, aggregate inference).
- Builder kiểm base/log.final/candidate.answer/hash/ID/order/schema; output mới từ chối ghi đè thư mục tồn tại. Không chạy lại tùy tiện vào output cũ.
- Trong các lượt Codex này chỉ thêm tools chẩn đoán, files submission/receipts và tài liệu. Chưa đổi agent/runtime/model. Workspace có thay đổi của người dùng/Claude từ trước; bảo toàn chúng, không reset/checkout/commit/push khi chưa được yêu cầu.
- Gold không được đọc trong inference hoặc builder. Không có public reference answers; các phép suy chỉ ở mức nhóm.

## 9. Prompt chuyển phiên

> Đọc `khoa/HANDOFF_V9_RESULTS_TO_CLAUDE.md`, báo cáo run và source/snapshot liên quan. Ba điểm portal đã có: v9 gốc0.262, bỏ132 final fix-kept0.286, khôi phục48 lượt đầu0.270. Suy ra nhóm48 là16 đúng/32 sai; nhóm84 là38 đúng/46 sai. Cả588 compute plan đều unavailable. Đánh giá ưu tiên mục7, phân biệt kết quả đã đo với giả thuyết. Nếu triển khai policy, dùng cờ và synthetic tests, không áp IDs public; giữ các nhóm repaired/unreviewed/fast+code riêng. Điều tra lỗi schema/context của plan trước khi thêm kiến trúc hoặc chạy public lớn. Giữ gold ngoài inference, bảo toàn worktree, không tự commit/push hay khởi động tài nguyên GPU ngoài phạm vi người dùng cho phép.
