# Bàn giao DataMate cho Codex

Cập nhật 2026-11-03. Tài liệu này là **danh sách việc** cần làm tiếp, theo thứ tự ưu tiên, kèm tiêu chí nghiệm thu. Flow đích đã được người dùng chốt.

## Đọc theo thứ tự

1. [README gốc](../README.md): thể lệ, chấm điểm. **Chỉ đọc.**
2. [AGENT_FLOW.md](AGENT_FLOW.md): §1 flow hiện tại, §2 flow đích (bỏ plan, đường nhanh).
3. [STATUS.md](STATUS.md): kết quả các run, cấu hình đang dùng.
4. [Phân tích run025723](analysis/qwen100_20261103_025723_858118.md): bằng chứng cho hướng mới.
5. [A10080_SETUP.md](A10080_SETUP.md): Colab (người dùng tự chạy).
6. Source liên quan trước khi sửa: `datamate/agent.py`, `prompts.py`, `contracts.py`, `llm.py`, `helpers.py`, `sop.py`, `loader.py`.

## Ràng buộc bắt buộc

- Code/artifact chỉ trong `khoa/`. **Không sửa** `README.md` ở root và `data_raw/`.
- Local là Windows, không có GPU: chỉ code và test CPU/mock. Người dùng chạy model trên Colab A100 40GB.
- Hai model cố định: `Qwen/Qwen3.5-9B` (coder, port 8000) và `Qwen/Qwen3.5-4B` (verifier, port 8001). BF16, thinking tắt, temperature 0, seed 0. Không thêm model.
- Cấu hình GPU đã chốt, không đổi nếu không được yêu cầu:
  - KV tuyệt đối 9B 6 GiB / 4B 1.5 GiB, prefill 2048, 6 worker, inflight 6, max_num_seqs 6 (`runtime_profiles.MODEL_BUDGET`).
  - Máy chấm 2 × 32GB, mỗi model một card; mỗi model ≤ 30.5 GiB (đo thật 25.62 / 10.12 GiB).
- Code budget **1 + 5 = 6 lần sinh code mỗi câu**, gồm ứng viên B. Mỗi câu 300 giây.
- Inference chỉ dùng câu hỏi, as_of_date, rulebook/calendar của split đang chạy và dữ liệu business. **Không đọc answers.jsonl, không logic theo business_id/question_id.** Gold chỉ dùng trong `tools/` và `evaluate.py` để kiểm chứng offline.
- Câu hỏi > rulebook runtime > SOP/helper. Rulebook train ≠ public ≠ (có thể) private.
- Không reset/clean git; workspace có nhiều file chưa commit. Không commit/push trừ khi người dùng yêu cầu.

## Lệnh hữu ích

```bash
# từ D:\ZAIC
export PYTHONIOENCODING=utf-8 DATAMATE_CACHE=khoa/.cache_local
python khoa/precache.py --data_dir data_raw/train/data          # cache bảng sạch (CPU)
python -m unittest discover -s khoa/tests                        # 54 test hiện đạt
python khoa/run.py --split_dir khoa/samples100 --data_dir data_raw/train/data --backend mock --out khoa/results/mock/submission.jsonl
python khoa/evaluate.py --help
```

---

## T1. Bỏ plan/plan_verify, siết verifier (việc nhỏ, làm trước)

Mục tiêu: giảm khoảng 21% thời gian model, bỏ vòng 4B bác nhầm và viết lại vô ích. Đặc tả ở AGENT_FLOW §2 "ĐƯỜNG SINH CODE".

| File | Thay đổi |
|---|---|
| `datamate/agent.py` | Bỏ lời gọi `plan`, `plan_verify` và vòng sửa plan. Payload `code` = `{feedback}`; `verify` = `{code, execution}`; `candidate_b` = `{candidate_A, feedback}`. Đếm riêng số lần sửa do 4B yêu cầu: **tối đa 2** (lỗi runtime/không có answer vẫn sửa trong ngân sách 6). Review hỏng sau 1 lần sửa format, hoặc bị cắt, **không** được thành `fix`: lưu ứng viên `unreviewed`; chỉ trả lời nếu một ứng viên độc lập khác (B hoặc đường nhanh ở T3) cho cùng đáp án. |
| `datamate/prompts.py` | Xoá TASKS `plan`, `plan_verify`. TASKS `code` yêu cầu mở đầu bằng comment `# PLAN:` ≤6 dòng (bảng/cột, kỳ = ngày cụ thể lấy từ `time_hints`, bộ lọc, luật rulebook, kiểu output); bắt buộc dùng `P.*`, `valid_orders`, `count_orders`… thay vì tự tính ngày/trạng thái. TASKS `verify`: tối đa 2 issue, mỗi issue một câu. |
| `datamate/contracts.py` | Xoá schema `plan_verify`. `ISSUES`: `maxItems` 2, item `maxLength` 200. |
| `datamate/llm.py` | `STAGE_TOKENS`: verify 384, select 256, code/candidate_b 3072; bỏ plan/plan_verify. |
| `warmup_servers.py` | Warmup schema đang dùng contract `plan_verify` → đổi sang `verify`. Nếu vLLM/xgrammar từ chối `maxLength`, warmup phải báo lỗi rõ ràng; khi đó bỏ `maxLength` khỏi schema, chỉ dựa vào max_tokens + prompt. |
| `tests/` | Sửa test đang tham chiếu plan. Cập nhật `test_single_gpu_fit.SalvageTests`: verify bị cắt → `unreviewed`, không phải `fix`. Thêm test: 2 lần `fix` thì dừng sửa; payload không còn khoá `plan`. |

Nghiệm thu:
- Toàn bộ unittest đạt.
- Chạy mock 100 câu xong; log mọi câu không còn event `plan`/`plan_verify`.
- Cập nhật AGENT_FLOW §1 cho khớp source.

## T2. Lớp ngữ nghĩa + hàm metric, kiểm chứng trên train bằng CPU (việc chính)

Mục tiêu: nhóm chỉ số bán hàng lõi (khoảng 67% train, 60% public) được tính bằng code tất định. Hiện 9B làm doanh thu đúng 0/7.

**`datamate/semantic.py`**: `build_views(tables, meta) -> Views` và cache cạnh pickle loader (`<pkl>.semantic-v1.pkl`).

- View chuẩn (cột chuẩn hoá, kiểu đã sạch):
  - `orders(order_id, order_date, order_ts, status_kind, customer_key, customer_name, customer_code, staff, channel, pay_kind, header_goods_total?)`
  - `lines(order_id, product_code, product_name, qty, qty_base, unit, line_amount, unit_price, cost_unit?)`
  - `products(code, name, group, base_unit, aliases)`
  - `payments(order_id, ts, amount, pay_kind)`
  - `returns(order_id, ts)`
  - `customers(code, name, group, ...)`
- Hai dạng dữ liệu phải hỗ trợ: header+lines tách bảng (POS, sqlite), hoặc một bảng phẳng mỗi dòng một dòng hàng (sổ tay). Trạng thái có thể nằm ở cột trạng thái, ở ghi chú, hoặc là dòng số lượng âm/bảng trả hàng/`SL trả` của bảng lô. Tái dùng `helpers.order_flags`, `cleaning.status_kind/pay_kind/person_key`.
- Ánh xạ bằng luật `col_key` + mô tả cột trong README.
- **Kiểm chứng**: order_id duy nhất ở header; join lines→orders ≥ 95%; Σ line_amount ≈ header_goods_total (nếu có) trên ≥ 95% đơn; cột ngày parse ≥ 95%; `status_kind` phủ ≥ 95% giá trị khác rỗng. Ghi `views.report` (vai trò nào đạt/không đạt, lý do).
- Chỉ khi luật không chắc mới gọi 9B `schema_map` (đặt ở T3).

**`datamate/metrics.py`**:
- `Intent` (dataclass/JSON) và `run(intent, views, P, rules) -> answer dict`. Mọi phép tính dựa trên `helpers`.
- Metric nhóm 1:
  - doanh thu: kỳ; so kỳ trước / cùng kỳ; theo ca, nhóm hàng, kênh, hình thức thanh toán, nhân viên, mặt hàng, nhóm khách; thuốc kê đơn/hoạt chất nếu có view;
  - số đơn, số đơn huỷ, tỉ lệ huỷ, trung bình mỗi đơn;
  - số lượng bán (quy về đơn vị cơ bản hoặc đơn vị được hỏi);
  - top-k / nhất hàng theo số lượng hoặc tiền; top-k khách theo tiền hoặc số đơn;
  - ngày / tháng / giờ cao nhất;
  - tăng liên tục (boolean); list nhiều tháng theo thứ tự;
  - số đơn/ngày vượt ngưỡng; số khách có ≥ n đơn;
  - Tết năm nay vs năm trước, trước Tết.
- Xếp hạng: tie theo mã tăng dần. Làm tròn theo `round_money/round2`. Kiểu output đúng README §5 (tháng → `YYYY-MM`).
- **Luật theo rulebook runtime**: mỗi metric khai báo các dòng rulebook phụ thuộc; so với bản train và public (lưu trong `datamate/rule_variants.py`); khác cả hai → metric trả `NotApplicable` để fallback. Biến thể khác nhau giữa train/public (ví dụ đơn trả sau kỳ vẫn bị loại khỏi doanh thu kỳ đặt) là tham số của hàm, chọn theo rulebook runtime.
- Unanswerable có quy tắc: kỳ hoàn toàn ngoài khoảng dữ liệu; thiếu vai trò bắt buộc (không có giá vốn → lợi nhuận; không có nhân viên → câu nhân viên; không có địa chỉ/giới tính/nhóm khách …).

**`datamate/intent_rules.py`**: parser luật, tất định, tổng quát (không theo business):
- Câu hỏi tiếng Việt có/không dấu, viết tắt: `dthu`, `th3/2026`, `T7/2025`, `Th 1/26`, `8-2026`, `02/2025`, `hqua`, `bữa qua`, `tuần rồi`, `quý 2/2026`, `dịp Tết`.
- Tái dùng `sop.classify` và `sop.parse_time_expr`.
- Thực thể (hàng/khách/nhóm/nhân viên) khớp với view bằng `helpers.match_name` (bỏ dấu, khớp mờ).

**`tools/validate_metrics.py`**: chạy intent_rules + metrics trên **toàn bộ 3000 câu train** (dùng rulebook train), so gold bằng `evaluate.matches`. Ghi `validation/metrics_train.json`: theo category, có coverage (parse được / tổng), accuracy trên phần parse được, danh sách câu lệch (id, câu hỏi, đáp án, gold). Chạy thêm trên `public_test` chỉ để đo coverage và lỗi chạy (không có gold).

Nghiệm thu T2:
- Mọi business train + public build views không exception; `views.report` rõ ràng.
- Nhóm 1 trên train: accuracy **≥ 95%** trên phần parse được, coverage ≥ 80% số câu của các category đó. Ghi số thật vào STATUS.md, kể cả khi chưa đạt.
- Unittest cho semantic/metrics/intent_rules bằng dữ liệu tổng hợp nhỏ.

## T3. Ý định bằng 9B + tích hợp đường nhanh vào agent

| File | Thay đổi |
|---|---|
| `datamate/contracts.py` | Schema `intent` (khớp `Intent`), `intent_verify` (`{"choice":"rules|llm|none","issues":[...]}`), `schema_map` nếu dùng. |
| `datamate/prompts.py` | TASKS `intent`: few-shot 10–20 câu train đa dạng kèm intent đúng (lấy từ intent_rules đã khớp gold; **không** đưa đáp án số). Context rút gọn: tên view/cột chuẩn, giá trị nhóm/kênh/ca, mốc thời gian đã quy đổi. |
| `datamate/agent.py` | Đường nhanh theo AGENT_FLOW §2 [F1]–[F4]: rules và 9B intent; trùng → chạy; lệch → 4B `intent_verify`; none/NotApplicable/lỗi → đường sinh code. Câu hard hoặc nghi ngờ → chạy thêm đường sinh code làm B, so sánh. Log `path`, `intent_rules`, `intent_llm`, `views_report`, kết quả. |
| `datamate/llm.py` | STAGE_TOKENS intent 256, intent_verify 256, schema_map 1024. |
| `run.py` | Build/nạp views mỗi business một lần (cache). |
| `tests/` | Mock LLM trả intent cố định → agent đi đường nhanh, không gọi `code`; intent lệch → gọi `intent_verify`; NotApplicable → fallback sang code. |

Nghiệm thu: unittest đạt; mock100 chạy xong; log có `path` ∈ {fast, code, fast+code}.

## T4. Chạy lại 100 câu trên Colab (người dùng chạy)

- Nhắc người dùng upload toàn bộ `khoa/` lên Drive và chạy `colab_run.ipynb` (A100 40GB, profile a10040) vào thư mục kết quả mới.
- Khi có `results/<run>/`: viết `analysis/<run>.md` theo mẫu file run025723, gồm:
  - PA, đúng/sai/abstain, theo kiểu và theo category, theo `path`;
  - wall time;
  - ma trận verifier;
  - độ chính xác intent (so intent_rules nếu khớp gold).
- Mốc so sánh: run025723 = 40/17/43, PA 0.23, 2799 giây.

## T5. Metric nhóm 2

Theo thứ tự tần suất trong đề:
- công nợ: dư nợ đến hết ngày X; top khách nợ (table `khach_hang`, `so_tien_no`); nợ thêm/trả được trong kỳ; quá hạn; trả góp;
- nhập hàng: tổng tiền phiếu; giá nhập bình quân theo số lượng; nhà cung cấp chính / nhập nhiều tiền nhất;
- giá bán tại ngày D; hiệu ứng tăng giá N ngày trước/sau;
- giá vốn bình quân gia quyền, lãi gộp/lãi ròng (sổ chi phí);
- tồn kho cuối ngày, tồn theo đơn vị lớn `[nguyên, lẻ]`, lô sắp hết hạn;
- nhà thuốc: kê đơn / hoạt chất;
- giao hàng nhiều đợt;
- nhân viên chăm chỉ / bán nhiều; khách trung thành / sộp / hay đổi ý; giờ cao điểm;
- các luật ngành trong rulebook public: mẹ & bé, sửa xe, điện thoại.

Mỗi nhóm: thêm vào `metrics.py` + `intent_rules.py`, kiểm chứng bằng `tools/validate_metrics.py`, cùng tiêu chí ≥ 95%.

## T6. Đóng gói và máy chấm

- Docker: weights trong image, `predict.sh` (đọc `/data`, ghi `/result/submission.jsonl` và `/result/logs/`), chạy offline, `/data` read-only.
- Kiểm tra hai card 32GB (layout conservative: GPU0 coder, GPU1 verifier).
- Ước lượng thời gian 500 câu < 6 giờ, kể cả nạp model.
- Tính tất định: chạy 2 lần, |ΔPA| ≤ 0.03.
- Khai báo model và license trong README của khoa (không phải README root).

---

## Prompt gợi ý cho Codex

> Đọc khoa/HANDOFF.md, AGENT_FLOW.md, STATUS.md và analysis/qwen100_20261103_025723_858118.md, rồi xem source liên quan. Làm lần lượt T1 → T2 → T3 trong HANDOFF.md; mỗi việc phải đạt tiêu chí nghiệm thu và cập nhật STATUS.md/AGENT_FLOW.md bằng số thật. Giữ mọi thay đổi trong khoa/, không sửa data_raw/ hay README root, không đọc gold trong inference, không logic theo business_id/question_id, không đổi cấu hình GPU đã chốt. Local không có GPU: chỉ test CPU/mock; T4 do người dùng chạy trên Colab.
