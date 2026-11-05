# Bản sửa sau public PA0.286 — 2026-11-04

> **Đã được thay thế 2026-11-04:** dùng [PLANNING_ASSETS.md](PLANNING_ASSETS.md) và package `drive_upload_v7/khoa`. Các mô tả `bind` và hướng dẫn `drive_upload_v3` bên dưới là lịch sử của release trước, không phải answer path hiện hành.

## Trạng thái và bằng chứng

- Baseline model thật: `results/public1000_20261104_043027_524594`, 1000/1000 câu,172 abstain, điểm portal do người dùng cung cấp0.28600. Báo cáo: [analysis/public1000_20261104_043027_524594.md](analysis/public1000_20261104_043027_524594.md).
- Source dưới đây **chưa chạy model/GPU**. Không dùng điểm train100 PA0.72 hay mock để dự đoán PA mới.
- CPU acceptance source cuối: **217/217 tests đạt,28.429 giây**. Trong đó20 tests mới về phạm vi intent, selection/repair, namespace/date và generalization; nhiều subcase nằm trong mỗi test.
- Independent synthetic sales oracle:24 bộ schema/mã/thứ tự khác nhau ×6 metric =144 đối chiếu số học. Month-list tests:27 trường hợp (3 năm ×3 thứ tự tháng ×3 cách viết), giữ đúng số kỳ/năm/thứ tự.
- Synthetic mock100 source cuối: **100 output,100 logs,0 lỗi**,20.469 giây. Mock không sinh đáp án bằng model, không đo accuracy.
- Receipt/hash cuối: [validation/generalization_20261104_v2_acceptance.json](validation/generalization_20261104_v2_acceptance.json); test log: [validation/generalization_20261104_v2_tests.log](validation/generalization_20261104_v2_tests.log). Receipt v1 giữ để tra lịch sử trước khi đổi thứ tự assessment/decision.

## Những thay đổi đang chạy trong source

### Fast path: chỉ tính những gì biểu diễn được

1. Intent có metric `unsupported`: mô hình được phép chuyển sang Python/SQL thay vì bị ép chọn một phép tính gần nghĩa. Unsupported không phải unanswerable.
2. `intent_guard.py` kiểm candidate trên cả câu gốc và câu normalize: scope ngoài thư viện, điều kiện group/shift/size bị mất, list nhiều kỳ sai số lượng/năm/thứ tự, denominator bị thu hẹp ngoài API whole-shop, nhiều measure khác nhau.
3. Các phép tính tiền khác doanh thu, ranking chưa được hiện thực và nghiệp vụ ngoài API chuyển code. Không thêm đáp án, tên doanh nghiệp, public few-shot hay logic theo ID.
4. Validate status/missing/prescription/weekday và từng branch splits; không chấp nhận các filter mà evaluator sẽ bỏ qua. Share không được numerator subset rỗng; mỗi split phải có một period tương ứng.
5. Không map/audit được role chuyển code, không tự kết luận dữ liệu không tồn tại. Composite item cells phải có phép phân rã trước khi dùng fast item/group/size/quantity; doanh thu tổng vẫn dùng được khi đủ audit.
6. Parser thời gian giữ thứ tự văn bản, xử lý năm dùng chung trong danh sách tháng, hỗ trợ ISO day trước khi phân tích tháng con. Normalize bị loại khi thêm/bớt/thay đổi số lượng token số.

Guard này có giới hạn ngôn ngữ: bắt những contract đã hiện thực, không chứng minh hiểu mọi câu hỏi tiếng Việt. Runtime rulebook vẫn ưu tiên; library không hỗ trợ thì đi general code.

### 4B chọn intent

Schema mới có `rules_issues` và `llm_issues`. Candidate có lỗi riêng chưa giải quyết hoặc null không được chọn. Nếu response tự mâu thuẫn, `_review` yêu cầu sửa format/decision trong tối đa2 calls; vẫn không hợp lệ thì none -> code. `issues` chung dùng giải thích lựa chọn/từ chối, không thay thế lỗi riêng từng candidate.

Wire schema/prompt yêu cầu ghi assessment trước decision: rules_issues/llm_issues trước choice; issues trước verdict của code verifier. Tác dụng lên chất lượng model chưa được đo, nhưng validator vẫn chặn quyết định tự mâu thuẫn dù thứ tự sinh nào.

Không coi JSON hợp schema là bảo đảm semantics đúng. Hiệu quả thực tế của selector mới cần đo bằng model; unit tests chỉ xác nhận không còn chấp nhận quyết định mâu thuẫn đã biểu diễn trong fields.

### Code, reasoning và review bản sửa

- Vẫn tối đa2 lượt sinh code trong300 giây/câu; structured bind nếu dùng vẫn tiêu lượt đầu.
- Code đầu **non-thinking**, output tối đa3072 tokens.
- Repair có feedback bật reasoning:4096 tokens khi còn>=150 giây,2048 khi còn ít hơn; cộng3072 tokens code. `--no_thinking` vẫn tắt tất cả.
- Mỗi candidate code có answer hợp lệ cần4B review: reasoning512 + output384 =896 tokens. ok cần issues rỗng và confidence>0.5; confidence không được coi là xác suất đúng.
- **Repair cũng được review**, tối đa2 review khi có2 candidate. Không có nhánh tự phát hành repaired/unverified.
- Chỉ còn một lượt code sau lỗi thì dùng lượt đó; không voting/candidate model/planner mới. Bản cuối bị fix/hỏng/không review được thì abstain.
- Cap request: normalize15s,intent25s,intent_verify20s,probe20s,bind45s non-thinking,verify45s,code đầu100s,code repair150s; tất cả bị chặn bởi deadline còn lại.
- Generation timeout giữ traceback trong `generation_errors` và cho phép repair còn lại. Invalid output/no answer được đưa vào feedback trước khi tốn verify.

Hai thay đổi policy (review lại repair và reasoning theo attempt) được thực hiện theo yêu cầu mới của người dùng sửa toàn pipeline. Chúng thay thế ràng buộc lịch sử1 verify/luôn thinking trong các kế hoạch cũ. GPU profile và phần cứng không thay đổi.

### Runtime và context

- Sandbox shim `helpers.P` và `runtime` trỏ cùng objects trong RAM của câu đang chạy; P.to_date/P.period gọi helper thật. Không có singleton ngày chung giữa các câu.
- Static checker bắt P.method không tồn tại trước sandbox; lỗi giữ nguyên để feedback thay vì bịa API.
- `code_normalization.py` chỉ sửa literal ISO trong phép so pandas `.dt.date` sang date object. Không đổi filter/nghiệp vụ/số học; giữ code thực chạy và audit. Chương trình động/ambiguous được để nguyên.
- Profiler version3 có actual dtype (`datetime64`,nullable Int64,object...) để code xử lý ngày/NA đúng. Semantic cache tự invalidates theo source hash.
- Prompt nhắc dùng Period.mask cho ngày inclusive, chuẩn hóa hai phía entity match, tra bảng lookup/README cho ghi tắt/components. Phần quan trọng vẫn là contract/validator, không chỉ prompt.
- Warmup exception nay in role/stage và lỗi gốc, thay vì chỉ yêu cầu đọc warmup.json. Schema mới vẫn được warmup trước dataset.
- Debug summary thêm path counts,intent rejection reasons,accepted candidate attempts,generation timeouts. Bundle không copy lồng các thư mục drive_upload cũ.

## Phần chưa chứng minh/giới hạn còn lại

- Không có gold public; không biết câu nào trong271 sai suy ra từ PA đã được sửa đúng, cũng không có PA mới.
- Chưa có measured accuracy trên doanh nghiệp private/holdout model sạch. Synthetic schema permutations không thay thế phép đo đó.
- Chưa thêm bộ tính chuyên biệt cho mọi ngành. Thu máy cũ, công nợ biến động, loyalty, loại hàng từ từ điển, components... đi Python/SQL khi fast không biểu diễn được. Đây không phải tự động abstain, nhưng kết quả phụ thuộc model sinh code và review.
- Structured debt binding chưa có successful public dispatch ở baseline. Giữ kiểm tra grain/policy/reference; không nới validator để ép dispatch. Timeout cap mới tránh để bind dùng hết300 giây, không chứng minh chất lượng bind tăng.
- Không khẳng định reverify luôn tăng PA: có thể tăng abstain nếu verifier báo nhầm. Cần theo dõi acceptance/rejection và thời gian trên run model mới; không tự bỏ guard để tăng coverage.
- Không thay checkpoint, fine-tune, số workers,KV,context,prefill hay per-model memory limits. Không đọc gold trong inference, không sửa data_raw/root README.

## Chạy Colab và giữ kết quả

1. Upload **folder `khoa` bên trong `khoa/drive_upload_v3/`** thành `MyDrive/ZAIC/khoa`. Dùng đúng source mới; V1/V2 là bản cũ.
2. Giữ riêng `MyDrive/ZAIC/data_raw/public_test` và `MyDrive/ZAIC_assets`; không cần tải lại model/wheels.
3. Mở colab_run.ipynb, A10040, **RESUME_RUN_NAME=''**. Source/schema đổi nên không resume các run trước.
4. Run all: warmup strict schemas -> smoke -> inference -> validator/finalize -> export debug -> cleanup/unassign.
5. File nộp vẫn là `MyDrive/ZAIC/SUBMIT_PUBLIC/submission.jsonl`; logs/source hashes/debug bundle ở `khoa/results/public1000_<timestamp>/`.
6. Sau run, đối chiếu fast contract rejections,unknown-role fallbacks,code execution/date/API errors,verify1/verify2,final abstain và wall time. Đo PA bằng portal; không sửa theo ID/khôi phục đáp án public.

CPU receipt tái tạo với tên mới để không ghi đè artifact:

```powershell
$env:PYTHONIOENCODING='utf-8'
python khoa/validation/generalization_acceptance.py --name generalization_NEW_NAME
```

Local không có GPU. Người dùng chạy Colab cho bước model acceptance; không có tác vụ H200 nào được khởi động trong đợt này.
