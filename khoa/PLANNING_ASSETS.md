# Manifest, compute plan, evidence verifier và primitive registry

Ngày đóng băng CPU/mock: **2026-11-04**. Đây là source sau `GENERALIZATION_RELEASE`; chưa có điểm model/GPU mới.

## 1. Phân tích doanh nghiệp đúng một lần

`Profiler` dùng cache `profile-4-manifest1`. Khi doanh nghiệp được nạp, nó đo cấu trúc full-row có giới hạn một lần rồi tạo `business-manifest/1`: catalog bảng/cột/dtype, số dòng/null/distinct, candidate key/grain, role cấu trúc, join candidate/cardinality, provenance và `manifest_sha256`.

Manifest không chứa gold, question ID hay luật viết theo doanh nghiệp. Key/grain/role chỉ là giả thuyết; README/rulebook runtime vẫn xác lập nghĩa. Mọi câu cùng doanh nghiệp tái sử dụng object/cache này; packet theo câu chỉ ưu tiên relation liên quan và vẫn giữ catalog tổng quát.

Source: `datamate/business_manifest.py`, `datamate/profiler.py`.

## 2. `compute-plan/1` thay debt binder trong answer path

Sau probe và trước code fallback, 9B tạo JSON plan gồm:

- inputs: alias, bảng thật và grain dự kiến;
- filters: cột, toán tử, giá trị, căn cứ;
- joins: key hai phía, cardinality và coverage policy;
- steps theo dependency order: filter/join/derive/group/aggregate/sort/limit/checked_tool/format;
- output source/type, uncertainties và claim kiểm chứng được cho từng step.

Local validator từ chối bảng/cột bịa, alias trùng, dependency đi ngược, join key lệch và primitive không tồn tại. Plan không tính đáp án và không tiêu hai code attempts. Plan lỗi/truncated không chặn code fallback; log ghi `compute_plan.status=unavailable`. `debt_binding.py` chỉ còn để đọc/replay artifact cũ, Agent không route qua binder chuyên biệt.

Source: `datamate/compute_plan.py`, `datamate/agent.py`, `datamate/contracts.py`, `datamate/prompts.py`.

## 3. 4B kiểm claim bằng evidence ID cụ thể

Sau execution, Agent tạo `evidence_bundle` nối từng plan step với:

- `T<n>`: checked primitive audit;
- `E<n>`: independent CPU fact đo trước execution;
- `H<n>`: helper trace;
- `L<n>`: dòng code thật.

Khi có plan hợp lệ, 4B phải trả đúng một `claim_checks` cho mỗi step, đúng thứ tự. `supported` cần evidence ref; `contradicted` cần ref và issue; ID không tồn tại bị local validator loại; contradicted claim không thể đi với verdict `ok`. `unverified` là thiếu bằng chứng, không tự động là lỗi. Repair vẫn phải verify lại.

Source: `datamate/compute_plan.py::evidence_bundle/validate_claim_checks`, `datamate/verifier_context.py`, `datamate/contracts.py`.

## 4. Primitive nhỏ có version và audit

Registry `verified-primitives/1` là nguồn chung cho prompt, plan validator, static check, runtime và verifier. Audit ghi `primitive_id`, `primitive_version`, guarantees.

Primitive ghép nhỏ: `select_period@1.0.0`, `distinct_count@1.0.0`, `safe_sum@1.0.0`, `group_sum@1.0.0`.

Primitive cấu trúc/nghiệp vụ: `merge@1.1.0`, `debt@1.1.0`, `lot_balance@1.0.0`, `count_events@1.0.0`.

Version mô tả contract; passed audit không tự chứng minh model đã hiểu đúng nghiệp vụ.

## Flow code fallback hiện hành

1. Reuse manifest đã tạo lúc business init.
2. Một bounded probe tùy chọn.
3. Một non-thinking `compute-plan/1` call, tối đa 1536 output token/30 giây.
4. Code attempt 1 non-thinking nhận manifest, plan, registry và probe.
5. Sandbox chạy; primitive phát versioned audit; CPU evidence đo trước mutation.
6. Tạo evidence bundle theo plan.
7. 4B kiểm từng claim bằng evidence IDs rồi verdict.
8. Nếu `fix`, attempt 2 bật reasoning, nhận feedback; execution/evidence/verify lặp lại. Không phát hành repair chưa review.

Fast path audited không bị ép gọi plan; plan chỉ phát sinh ở code fallback/corroboration.

## Nghiệm thu thật

- Receipt cuối: `validation/planning_assets_20261104_v4_acceptance.json`.
- **223/223 CPU tests đạt, 38.170 giây** trong acceptance cuối.
- Synthetic mock100: **100 output / 100 log / 0 lỗi**, 21.000 giây.
- Test mới kiểm manifest chỉ dựng một lần, hash tái sử dụng, plan chặn dependency/cột bịa, primitive nhỏ ghép được, audit có version và verifier chặn evidence ID giả.
- GPU profile hash vẫn `374081a4aaa6ed22de8d7cea678e8a5a7d7ee9b245d5496cbb145da3ebb02dd2`.

Chưa chạy model thật nên không được gọi đây là tăng PA/accuracy. Run Colab mới phải dùng output mới, không resume source cũ; cần đo plan valid/unavailable, primitive usage, claim-check validity, đúng/sai/abstain và latency.

`export_debug.py` lưu sẵn các counter `compute_plans`, `primitive_calls`, `evidence_claims` và `verifier_claim_checks` trong `debug_summary.json` để phân tích run Colab sau đó; các counter này không phải accuracy.
