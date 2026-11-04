# Kế hoạch tiếp tục sau run H200 PA 0.60

Cập nhật 2026-11-03 tối: **P0 và P1 đã xong** (xem bảng trạng thái cuối file và [phân tích run P0/P1](analysis/h200_p0_p1_20261103.md)); P2–P4 còn lại. Mô tả từng P dưới đây giữ nguyên làm tiêu chí nghiệm thu. Đợt bàn giao chỉ sửa tài liệu. Đọc [HANDOFF.md](HANDOFF.md), [STATUS.md](STATUS.md), [AGENT_FLOW.md](AGENT_FLOW.md) và [báo cáo run thật](analysis/h200_context_tools_probe100_20261103.md) trước khi sửa source.

## Mốc đối chiếu và mục tiêu

Run `results/h200_context_tools_probe100_20261103/`: **69 đúng / 9 sai / 22 abstain, PA 0.60**, 1408.891 giây inference; toàn workflow 1716.735 giây. Có **6 lỗi runner**, probe **34 completed / 16 unavailable / 50 không dùng**, **0/92 execution dùng checked tools**. Không có infrastructure error. CPU suite gần nhất **146/146**, 20.570 giây; đây là số trước các sửa dự kiến.

Mục tiêu là loại lỗi phần mềm làm mất câu, làm probe có contract nhất quán, rồi khiến công cụ có kiểm chứng thực sự được dùng khi đủ điều kiện. Sau đó mới sửa các bất biến công nợ/tồn kho. Không tối ưu PA bằng alias, hằng số, code theo ID hoặc bằng cách sửa dựa trên public.

Tập 100 đã xem và từng được dùng phát triển; chỉ là regression. Mức tăng 0.48 → 0.60 đi cùng nhiều thay đổi và khác KV H200, không quy cho một thành phần. Không có holdout doanh nghiệp sạch để tuyên bố tổng quát hóa.

## Ràng buộc giữ nguyên xuyên suốt

- Chỉ thay đổi trong `khoa/`; không sửa root README hoặc `data_raw/`. Không reset/clean Git; giữ thay đổi dở có sẵn. Không commit/push nếu chưa được yêu cầu.
- Local Windows không GPU: test CPU/mock/synthetic. Không cài vLLM/GPU local để thử. Không thêm model, fine-tune, candidate voting hoặc khôi phục plan/plan_verify cũ.
- Hai checkpoint BF16 cố định: Qwen3.5-9B + Qwen3.5-4B. H200 KV **11/8 GiB**; Colab/máy chấm KV **6/1.5 GiB**. Mỗi model <30 GiB; 6 workers/inflight/sequences, context 32768, prefill 2048. Không sửa cấu hình GPU để xử lý lỗi logic.
- Mặc định **2 lượt sinh code / tối đa 1 lượt verify / 300 giây mỗi câu**. Probe tối đa **1 request, 3 checks, 512 output token, 5 giây tổng local**, report <=6000 ký tự. Thinking chỉ code/verify; không tăng budget để chữa contract.
- Inference không đọc gold; không logic theo business_id/question_id hay học luật riêng từ các câu sai. ID chỉ phục vụ nhóm dữ liệu, log, resume và đánh giá offline. Không dùng public để phát triển.
- Tham chiếu nguồn luật runtime không đồng nghĩa hiểu đúng luật. Không tự suy ra grain nghiệp vụ từ uniqueness hoặc lấy khoảng ngày quan sát làm bằng chứng dữ liệu đầy đủ.
- Đã cho phép real prompt xử lý trong RAM/GPU H200 qua SSH theo điều kiện bảo mật: alias tên nhạy cảm ở local, không đưa tên/thông tin nhận diện cuộc thi lên remote, không upload source/data/report/debug bundle, không lưu request payload. Chỉ generic service trong folder remote được phép; không đụng tenant khác. Xong phải stop/clean.

## P0 — Sửa kết quả None, cô lập lỗi từng câu và giữ traceback

**Ưu tiên đầu tiên.** Source: `datamate/agent.py` (`solve`, `_fast_path`, `_code_path`), `run.py` (`business_job`, validation/writer), `evaluate.py` (chỉ sửa guard nếu cần, không đổi cách chấm), các test runtime/router/pipeline.

### Bằng chứng và phần chưa biết

`results/h200_context_tools_probe100_20261103/error_reproduction.json` là mock tái hiện độc lập: fast trả None → code ném TimeoutError → solve có thể trả None → validate_prediction gọi `.get()` gây lỗi ngoài cùng. Handler business hiện bắt cả batch, có thể biến phần câu còn lại thành abstain và mất lỗi gốc. Sáu log thật chỉ có NoneType.get/seconds=0, không có events; **chưa xác nhận exception gốc của sáu câu**. Rebuild loader/views/profiler/sandbox/Agent với cùng cache không tái hiện lỗi. Không gán chắc do OOM, loader hay timeout thực tế.

### Cách sửa

1. Đặt ranh giới rõ giữa “không chọn được fast path” nội bộ và prediction trả ra khỏi solve. Mọi đường lỗi thông thường phải trả prediction hợp lệ, thường abstain, cùng log đầy đủ; không để final=None lọt ra ngoài.
2. Bọc toàn bộ bước có thể lỗi của một câu, kể cả dựng context/log và validate output. Giữ error type/message, traceback, stage/attempt, thời gian thực và events trước đó. Không ghi API key/header hay locals chứa secret.
3. Tách lỗi khởi tạo business khỏi lỗi từng câu. Init lỗi có thể ảnh hưởng cả business nhưng phải có stage/traceback; một câu lỗi sau init không làm bỏ các câu còn lại, không phát lại các câu đã hoàn tất.
4. Giữ cơ chế stop batch khi model service chết. Không chuyển infrastructure error thành một loạt abstain; sentinel None ở giao thức dừng runner phải được phân biệt với prediction từ Agent.
5. Giữ deadline toàn câu/toàn run, fsync/resume, không tạo lại sandbox hoặc gọi model thêm một lần vô điều kiện sau lỗi.

### Nghiệm thu

- Mock lỗi tại context, code call, execution, review và validation: solve trả dict hợp lệ, log giữ lỗi đầu tiên và traceback; không có NoneType.get thứ cấp.
- Batch 3 câu cùng business, câu giữa lỗi: câu đầu/cuối vẫn hoàn tất, mỗi ID ghi đúng một row/log, câu cuối không bị ảnh hưởng. Thêm business khác để kiểm tra không lây lỗi qua worker.
- Init business lỗi: log ghi rõ init stage; không giả làm lỗi model. Server 500/chết: runner exit khác 0, giữ run_failure, không ghi cả phần còn lại thành abstain.
- Test fast+code giữ metric không đáng ngờ khi đối chiếu lỗi theo chính sách hiện tại; 0/rỗng không được coi là đã xác nhận.
- Chạy CPU suite và lưu số thật mới. Không đánh dấu P0 xong chỉ vì không còn traceback hiển thị.

## P1 — Đồng bộ schema, prompt và validator probe

Source: `datamate/probes.py`, `contracts.py`, `prompts.py`, `llm.py`, `agent.py`; test `test_context_tools_probe.py` và test client hợp đồng.

### Cách sửa

Giữ một định nghĩa contract làm nguồn chung cho schema và validator. Ràng buộc theo op:

| Op | Số cột trái | Phần phải/giá trị |
|---|---:|---|
| describe | 1–3 | right_table=null, right_columns=[], value=null |
| key | 1–3, không trùng | right_table=null, right_columns=[], value=null |
| join | 1–3, không trùng | Bảng phải tồn tại; số khóa phải bằng số khóa trái; value=null |
| date_bounds | đúng 1 | right_table=null, right_columns=[], value=null |
| find_values | đúng 1 | right_table=null, right_columns=[]; value=null hoặc literal search <=80 ký tự |

limit vẫn 1–5; checks tối đa 3. Nên dùng schema theo biến thể op để model bị ràng buộc ngay khi sinh. Xác nhận tương thích structured output vLLM hiện có trong smoke P4; không mặc định CPU schema validation chứng minh server hỗ trợ mọi từ khóa. Validator vẫn phải kiểm tên bảng/cột và quan hệ hai phía mà JSON schema không tự kiểm được.

Không âm thầm bỏ cột, chỉ dùng cột đầu, thay bảng, hoặc giảm limit sai rồi coi là thành công. Nếu chọn cơ chế tách một yêu cầu nhiều cột thành checks thì phải định nghĩa tường minh, không vượt 3 checks/5 giây và ghi đủ yêu cầu gốc; tránh sửa ngầm theo từng câu. Không tăng token: run vừa rồi 0 probe response bị length.

### Nghiệm thu

- Mỗi op có plan hợp lệ đi qua schema lẫn validator. Plan date_bounds/find_values nhiều cột bị chặn ở contract cấu trúc, không còn “schema cho phép nhưng local bác vì số cột”.
- Cross-table/key tồn tại, duplicate keys trong spec, field lạ, SQL/Python op, limit bool/ngoài miền, checks quá nhiều, JSON bị cắt đều được kiểm đúng.
- Dữ liệu không bị sửa; probe fail/timeout không tiêu tốn code attempt và không gọi lại probe; server chết không bị nuốt lỗi.
- Fixture gồm tên cột dài, dấu tiếng Việt, composite key và hai bảng có tên khóa khác nhau. Đổi tên/đảo cột không thay kết quả đo.
- CPU/mock chứng minh max 1 probe, 2 code, 1 verify và deadline 300 giây. Lỗi runtime khác vẫn có thể tồn tại; không hứa 100% mọi probe sẽ thành công trên dữ liệu bất kỳ.

## P2 — Nối binding/dispatch để checked tools thực sự được dùng

Source chính: `datamate/verified_tools.py`, `sandbox.py`, `agent.py`, `prompts.py`, `data_context.py`, `semantic.py`; bổ sung module binding trong `datamate/` nếu cần. Không sửa theo ID shop/câu hỏi.

### Thiết kế nên làm

1. Định nghĩa binding tường minh: phép tính, bảng, cột, grain, khoảng thời gian, đơn vị, filter, chính sách và tham chiếu luật runtime. Phân biệt candidate mapping với mapping đã được kiểm chứng; thiếu/ambiguous phải NotApplicable.
2. Dùng binding được chấp nhận để dispatch công cụ qua lớp local kiểm soát, thay vì chỉ mong Python tự gọi tools. Có thể tận dụng các view đã audit; không lấy độ tin cậy từ tên cột hoặc classifier đơn lẻ.
3. Với phần cần 9B hiểu mapping, dùng request code hiện có cho lựa chọn/binding có cấu trúc hoặc nhánh code gọi API; **không tự thêm vòng planner/review/model call**. Ghi rõ contract và cách đếm attempt trước khi triển khai; tối đa 2 lượt code + 1 verify vẫn giữ.
4. Binding không được thực thi arbitrary Python/SQL. Chỉ whitelisted tool và kwargs hợp lệ. Status/channel/units/policy phải có căn cứ runtime, không lấy hằng số từ train/public; không coi một quote bất kỳ >=12 ký tự là bằng chứng ngữ nghĩa đầy đủ.
5. Không có mapping đủ chắc → chuyển code/fallback hiện tại. Nếu tool đã chạy rồi contract fail, giữ failed audit; không lách bằng chạy lại phép tính không kiểm tra trong cùng attempt để trả đáp án. Lượt sửa phải giải quyết lỗi hoặc bỏ kết luận.
6. Audit phải nêu tool, binding, source rules, input/output grain, coverage, ngày, totals và pass/fail/not_applicable. Audit rỗng = chưa dùng tool, không phải passed. Bảo đảm traceback không bị nuốt và audit tồn tại dù stdout dài.
7. Prompt dùng chữ ký đúng cùng ví dụ synthetic tối thiểu; không thêm few-shot từ các câu sai của bộ 100. Việc chỉ thêm prompt không đủ nghiệm thu P2.

### Nghiệm thu

- End-to-end CPU/scripted LLM: câu phù hợp thực sự dispatch `tools.debt`, `tools.lot_balance`, `tools.count_events`, `tools.merge` và nhận audit; không chỉ test trực tiếp method.
- Đổi tên bảng/cột, đảo dòng, đổi mã giả, composite key khác, thêm ngành/schema chưa biết: mapping đúng thì kết quả bất biến; ambiguous/thiếu thì không cưỡng ép tool hoặc trả số 0.
- Payment một-nhiều không nhân tổng; stock theo product+lot(+location nếu có); sự kiện giao có nhiều dòng chi tiết vẫn được đếm đúng distinct grain.
- Filter/đơn vị/rule runtime khác làm dispatcher từ chối khi chưa hỗ trợ. Model bắt ToolContractError vẫn không thể coi execution đó là thành công.
- Report tách requested/bound/executed/passed/failed/not_applicable và lý do; ghi denominator số câu/execution. Tăng số lần dùng tool không tự là bằng chứng chính xác hơn.

## P3 — Cải thiện công nợ trước, rồi tồn kho/lô

Chỉ bắt đầu sau P0–P2 đạt CPU acceptance. Run hiện tại: debt **0 đúng / 2 sai / 4 abstain**; inventory **1 đúng / 2 sai / 4 abstain**. Không dùng các con số này để suy ra một policy chung cho mọi doanh nghiệp.

### Công nợ

Kiểm grain header duy nhất và payment unique; aggregate payment trước join; cutoff bao gồm hết ngày; chỉ lấy đơn đã phát sinh; opening balances, credit/overpayment, COD/hủy/hoàn theo runtime rules. Không suy diễn số dư lịch sử bị thiếu hoặc dùng line amount thay invoice total. Đối soát tổng header/paid/raw balance/clip policy; ghi rõ payments ngoài headers đã lọc.

Test synthetic: nhiều payment/đơn, payment trễ cuối ngày và sau cutoff, duplicate header/payment, prepayment nếu runtime cho phép, overpayment và hai policy, returned/cancelled/COD khác luật, thiếu opening balance, đơn vị tiền khác/không biết, khách trùng tên khác mã, null/không hợp lệ. Policy không được chứng minh phải fallback/NotApplicable.

### Tồn kho/lô

Snapshot ở ngày cụ thể + signed movements trong khoảng sau snapshot đến cutoff; grain product+lot và warehouse nếu cần, cùng base unit. Không dùng tồn tổng sản phẩm làm proxy cho tồn từng lô. Missing opening mặc định reject; zero chỉ khi runtime có căn cứ. Bảo toàn tổng qua aggregate/join; không nhân bản theo bảng sản phẩm hay chứng từ.

Test synthetic: hai lô cùng sản phẩm (một hết/một còn), cùng mã lô ở hai sản phẩm/kho, movement sau cutoff, snapshot tương lai, duplicate movement, thiếu snapshot/coverage, chuyển kho/đổi đơn vị chưa rõ, tồn âm, lô hết hạn theo as_of. Không tự bổ sung chính sách tồn âm/hạn dùng nếu runtime chưa quy định.

### Nghiệm thu P3

Từng policy được hỗ trợ có fixture độc lập và đối soát tính tay; trường hợp không hỗ trợ từ chối tường minh. Kết quả bất biến khi rename/reorder/đổi mã giả, không đọc gold hay cắm giá trị từ bộ 100. Không sửa chính sách repaired/unverified chung hoặc thêm reviewer trong cùng đợt nếu không có thử nghiệm riêng.

## P4 — Kiểm chứng tích hợp rồi mới chạy model thật

1. Chạy test mục tiêu sau mỗi P; sau thay đổi code cuối chạy toàn suite một lần. Thêm test có ý nghĩa, không test chỉ lặp lại implementation. Lưu stdout UTF-8, số test, thời gian, source hash và giới hạn chưa kiểm chứng vào `validation/`.
2. Chạy mock CLI trên **100 câu hoàn toàn tự tạo**, nhiều schema/ngành/keys/policies; đảm bảo đủ rows/logs, không lỗi mất dữ liệu. Script `validation/context_tools_probe_smoke.py` hiện dùng thư mục kết quả cố định và từ chối ghi đè; dùng thư mục mới. Mock luôn abstain không đo PA.
3. Kiểm hash các file GPU/notebook/remote so với snapshot đã chốt. Không sửa output run PA 0.60 hay metadata đầu vào cũ. Khóa source trước chạy và kiểm lại hash sau chạy.
4. Nếu tiếp tục chạy H200, dùng cơ chế `all` có trap stop/clean, warmup/smoke contract trước dataset. Việc dùng prompt thật đã được chấp thuận theo ràng buộc nêu trên; không cần hỏi lại chỉ vì đổi agent. Colab do người dùng chạy; local không GPU. Không khởi động GPU chỉ để đọc/tổ chức tài liệu.
5. Chạy **một** full100 regression với cùng input hash, output directory mới; chỉ evaluate gold sau inference. Không lặp nhiều seed rồi chọn run có điểm cao nhất. Không coi đây là holdout, không dùng public để vá lỗi.
6. Báo cáo đủ correct/wrong/abstain/PA, wall inference và setup, peak VRAM từng model, lỗi từng stage/traceback, probe requested/completed/unavailable/ops/latency, tool dispatch và audit theo denominator, outcomes theo path/category. Đánh giá candidate thực thi riêng nếu nói về chất lượng review, không lấy outcome cuối đã được fast override làm nhãn candidate.
7. Nghiệm thu thực tế: không còn đường None cascade/mất traceback; không còn lỗi số cột do schema/validator bất nhất; có checked-tool dispatch thực sự trên câu đủ điều kiện. Không đặt chỉ tiêu PA hoặc tỷ lệ tool call tùy ý để ép kết quả. Nếu chất lượng giảm, báo cả regression và trade-off; không xóa run hay hạ guard.
8. Export debug bundle ở local sau khi thêm report/audit/receipt, xác nhận server/tunnel/watchdog đã dừng, key/log/tmp remote được dọn. Cập nhật STATUS/AGENT_FLOW/HANDOFF bằng số thật; các P chưa đạt phải ghi đang dở.

## Trạng thái công việc khi bàn giao

| Việc | Trạng thái |
|---|---|
| P0 runner/traceback | **Xong** 2026-11-03: test `tests/test_runner_isolation.py`; run H200 0 lỗi runner |
| P1 probe contract | **Xong** 2026-11-03: `probes.OPS` chung; run H200 probe 53/3/44, 0 lỗi số cột |
| P2 tool binding/dispatch | Chưa triển khai; run mới 1/103 execution gọi `tools.debt`, fail do kwarg bịa |
| P3 debt/lot semantics | Chưa triển khai; run mới debt 0/0/6, inventory 3/0/4 |
| P4 đánh giá source sau sửa | Đã chạy cho P0/P1: `results/h200_p0_p1_20261103/`, 71/6/23, PA 0.65; lặp lại sau P2/P3 |

Xem [HANDOFF.md](HANDOFF.md) để lấy lệnh, đường dẫn artifact và đoạn prompt mở phiên Claude. Bản kế hoạch trước đợt bàn giao được giữ ở [history](history/20261103_before_claude/IMPROVEMENT_PLAN.md).
