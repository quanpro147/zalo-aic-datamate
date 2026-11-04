# Research: hỏi đáp bảng dữ liệu không fine-tune

Ngày đối chiếu nguồn 2026-11-03. Chỉ tìm bằng từ khóa kỹ thuật công khai, không gửi dữ liệu/source/đặc điểm nhận diện dự án lên web. Đây là nghiên cứu và đề xuất, chưa triển khai các thay đổi dưới đây. Phân biệt shared task có ranking, benchmark nghiên cứu và blog tự báo cáo.

## Các nguồn phù hợp

| Nguồn | Cách làm đáng học | Điều kiện khi áp dụng |
|---|---|---|
| TeleAI/TableReasoner, SemEval-2025 Task 8 tại ACL workshop | Tạo schema có mô tả ngữ nghĩa; phân rã câu hỏi, tìm cột/giá trị liên quan, tạo schema tập trung; code chạy và nhận observation | Mượn schema linking và vòng khám phá; thành tích cuối của đội không phải bằng chứng 9B không fine-tune đạt cùng điểm |
| Samsung Research Poland, cùng shared task | Làm sạch, tóm tắt bảng, chọn cột, xác định kiểu output, sinh Python/SQL và sửa lỗi | Không bê hệ 8 model hoặc classifier đã fine-tune; chỉ chọn phần context/code/format phù hợp hai checkpoint hiện có |
| DS-STAR, Google Research trên DABStep/KramaBench/DA-Code | Phân tích file trước; lập kế hoạch, chạy code, kiểm tra rồi sửa bước thiếu/sai | Bằng chứng nghiên cứu với model lớn; verifier 4B chưa được chứng minh thay thế tương đương. Không khôi phục nhiều vòng plan chỉ vì tên framework |
| ReFoRCE, nghiên cứu trên Spider 2.0 | Nén schema, chốt dạng đáp án, khám phá cột bằng truy vấn nhỏ trước khi giải | v1 giới hạn output probe 100 dòng/5KB; có thể mượn ý tưởng bounded probes, không bê mọi SQL dialect hoặc thêm cột đáp án |
| CHASE-SQL, ICLR 2025/BIRD | Các candidate có cách phân rã khác nhau; thực thi rồi chọn | Selector của paper được fine-tune. Chỉ sinh nhiều lần/vote không tương đương kết quả paper |
| OceanBase DataPilot, blog kỹ thuật chính chủ | Version hóa schema/statistics, định nghĩa metric và primitive code; có cổng regression/contract/cost trước đưa asset vào dùng | Đây là tự báo cáo của nhà cung cấp, không phải kiểm chứng độc lập; tuyệt đối không lấy gold/test để xây metric definitions cho bài nộp |
| Spider 2.0, ICLR 2025 | Benchmark nhấn mạnh metadata, tài liệu và workflow doanh nghiệp nhiều bước | Lấy yêu cầu đánh giá tổng quát; không so trực tiếp execution accuracy với PA hoặc dùng điểm công bố làm mục tiêu của pipeline |

### Kiểm chứng nguồn và thứ hạng

Báo cáo BTC SemEval có bảng Full: TeleAI 95.02, SRPOL 89.66 (hạng 3 tổng, hạng 2 open), Core Intelligence 87.16 (hạng 7 tổng). Một số bài đội tự ghi thứ hạng/điểm khác; ưu tiên bảng BTC và nêu track. Không coi kết quả của hệ có fine-tune/voting là kết quả riêng no-fine-tune. [BTC SemEval](https://aclanthology.org/2025.semeval-1.324.pdf)

TeleAI mô tả schema linking theo nhiều bước, thu hẹp thông tin theo câu hỏi và thực thi trong vòng suy luận. Paper có phương án không fine-tune và cả các cải tiến fine-tune/voting; chỉ học cấu phần suy luận khi giữ weights hiện tại. [Paper TeleAI](https://aclanthology.org/2025.semeval-1.240/)

Samsung có classifier loại đáp án fine-tuned và ensemble lớn, do đó phần đó bị loại khỏi phạm vi. Học tóm tắt/chọn cột/format/sửa lỗi. Không dùng con số hạng trong blog thay bảng BTC. [Bài chính chủ Samsung](https://research.samsung.com/blog/SemEval-2025-Task-8-LLM-Ensemble-Methods-for-QA-Over-Tabular-Data), [source](https://github.com/SamsungLabs/semeval2025-task8)

DS-STAR báo bỏ mô tả từ Data File Analyzer khiến accuracy DABStep hard còn 26.98%; thông tin nền về file quan trọng. Kết quả full 45.2 so với baseline 41.0 là metric/split khác, không ghép thành 45.2 ->26.98. Bài ghi rank tại 18/09/2025, không phải rank hiện tại. Framework dùng Gemini-2.5-Pro/GPT-5; không suy ra verifier 4B sẽ hoạt động tương tự. [Google Research](https://research.google/blog/ds-star-a-state-of-the-art-versatile-data-science-agent/), [repo chính chủ](https://github.com/google-research/ds-star)

ReFoRCE nêu nhược điểm sample rows thiên lệch, dùng truy vấn để hiểu cột/giá trị và sửa dựa execution. Score thay theo phiên bản paper; ở đây đối chiếu bản v1, không trộn với số bản mới. Không sao chép việc thêm cột output được Spider cho phép nếu contract của ứng dụng yêu cầu đúng kiểu/cột. [ReFoRCE v1](https://arxiv.org/html/2502.00675v1)

CHASE-SQL Table 1 trên BIRD dev: một query 63.01, self-consistency 68.84, oracle 82.79. Oracle chỉ là cận trên dùng ground truth; selector cuối có huấn luyện. Các số này không phải điểm của pipeline hiện tại và không chứng minh vote 4B có hiệu quả. [Paper ICLR](https://proceedings.iclr.cc/paper_files/paper/2025/file/974ff7b5bf08dbf9400b5d599a39c77f-Paper-Conference.pdf), [text v1/Table 1](https://arxiv.org/html/2410.01943v1)

DataPilot tách tài sản dài hạn khỏi context từng request, ghi version và đo regression trước cập nhật. Học cách quản lý primitive; không mặc định cần cài OceanBase. Blog có dùng golden answers để phát triển asset; không áp dụng vòng học đó lên tập đánh giá/public/private. No-fine-tune vẫn có thể bị overfit qua context và asset. Rank cao trong bài là lời tự báo cáo tại thời điểm viết. [OceanBase chính chủ](https://en.oceanbase.com/blog/24781555459)

Spider 2.0 là nghiên cứu doanh nghiệp thực tế, nhấn mạnh tìm metadata/tài liệu và nhiều bước SQL; phù hợp để nghĩ về schema mới nhưng không phải bài toán/metric giống hệt. [Paper ICLR](https://proceedings.iclr.cc/paper_files/paper/2025/file/46c10f6c8ea5aa6f267bcdabcb123f97-Paper-Conference.pdf), [repo chính chủ](https://github.com/xlang-ai/Spider2)


## Bổ sung quan trọng: bằng chứng no-fine-tune trên model nhỏ

Table 1 của TeleAI có Qwen2.5-7B code-based 69.15/69.92 và TableReasoner **without SFT** 81.61/82.95 (DataBench/DataBench Lite). Mức tăng Full là **12.46 điểm phần trăm** với framework, không phải fine-tune. Đây là bằng chứng phù hợp hơn con số 95.02 của hệ thắng cuối cùng; không cam kết cùng gain trên model/dữ liệu/metric khác. [Table 1, paper TeleAI](https://aclanthology.org/2025.semeval-1.240.pdf), [implementation chính chủ](https://github.com/ccx06/TableReasoner).

CCNU thử hai loại correction và báo code correction hữu ích, answer correction không hiệu quả trong thử nghiệm của họ. Điều này ủng hộ việc phân biệt lỗi thực thi có bằng chứng với phán xét ngữ nghĩa; không chứng minh mọi verifier đều vô dụng. [CCNU, SemEval workshop](https://aclanthology.org/2025.semeval-1.115/).

LyS có pipeline zero-shot chọn cột, làm rõ dtype và sửa theo lỗi. Dev tốt nhưng test giảm mạnh khi gặp kiểu dữ liệu/schema phức tạp. Đây là ví dụ không fine-tune vẫn có thể tổng quát kém; không lấy dev score làm dự báo doanh nghiệp mới. [LyS, SemEval workshop](https://aclanthology.org/2025.semeval-1.171.pdf).

## Khoảng cách cụ thể với pipeline hiện tại

| Hạng mục | Code hiện tại | Đề xuất cần thử |
|---|---|---|
| Context code | Giữ schema mọi bảng, rút mẫu khi quá dài | Packet theo câu hỏi, giữ catalog tổng quát và quyền đọc thêm |
| Sampling | Chủ yếu head(3), bounded categorical values | Mẫu đa dạng theo status/null/line grain/mốc ngày, lựa chọn bằng dữ liệu, không bằng gold |
| Quan hệ bảng | Model suy từ tên/mẫu; helpers có checked_merge | Join graph ứng viên + uniqueness/match-rate/cardinality đo trên dữ liệu thật, đối chiếu README |
| Grain | Chưa thành hợp đồng bắt buộc ở code fallback | Khai báo order/line/payment/lot/delivery grain rồi audit trước aggregation |
| Khám phá | Print rồi feedback tiêu một lượt code | Probe riêng, có giới hạn, trả kết quả local về 9B |
| Ví dụ trong prompt | Intent dùng toàn bộ 16 examples tĩnh | Thử chọn ít examples phù hợp bằng tags/lexical retrieval, giữ bộ frozen và không thêm đáp án test |
| Sửa lỗi | Runtime feedback và một lần review; repair được nhận không verify lại | Ưu tiên assertion có thể chạy, lỗi nào không đủ bằng chứng thì giữ uncertainty |

Đây là suy luận từ việc đối chiếu source và nghiên cứu, không phải tính năng đã có. Với bảng mới, unique key/match-rate chưa tự chứng minh ý nghĩa nghiệp vụ: vẫn cần README/rulebook. Mapping không chắc khác với dữ liệu chắc chắn không có; không biến sự không biết thành số 0 hoặc unanswerable.

## Thứ tự thử nghiệm đề nghị, giữ nguyên 9B + 4B

1. **A — focused context + measured join metadata**: rẻ hơn thêm LLM loop, xử lý trực tiếp nguy cơ chọn sai bảng/grain. Giữ các luật nền về trạng thái, ngày, làm tròn; tránh cắt mất bảng trả hàng/thanh toán chỉ vì không khớp từ khóa.
2. **B — một lượt probe tùy nhu cầu**: 9B có thể yêu cầu nhiều phép kiểm nhỏ trong một JSON request; local chạy và trả observation có bound rows/bytes/time. Mặc định thử một vòng trước, không mặc định 5–10 vòng. Chỉ dùng khi context chưa giải được key/entity/grain.
3. **C — primitive + execution contract**: mở ledger công nợ, stock theo lot và delivery grouping có typed mapping; dùng Period.mask/checked_merge và chứng cứ trước/sau. Luật khác runtime phải NotApplicable/fallback.
4. **D — candidate thứ hai khi cần**: nếu A–C vẫn mâu thuẫn thì mới thử hai cách tính khác nhau; không mặc định 5 mẫu chung prompt rồi vote. Thiếu cơ chế chọn đáng tin thì ưu tiên abstain.

Mỗi variant đo riêng sau code freeze. Không chỉnh examples/rules bằng các câu đánh giá sai rồi giữ nguyên tên holdout. Dữ liệu đã xem không trở thành holdout sạch chỉ bằng cách chia lại. Synthetic invariants là hàng rào regression, không phải lời chứng minh accuracy.

Chỉ có **research/doc** được thay đổi trong lượt bổ sung này; không bật server, đổi weights, sửa GPU profile hay triển khai A–D.

## Suy luận áp dụng cho code hiện tại — đề xuất của chúng ta

Nguồn trên gợi ý các hướng dưới đây; hiệu quả với 9B+4B phải đo, chưa được chứng minh bằng benchmark của tác giả.

### P0. Nâng context thay vì nhồi thêm context

Hiện code nhận schema mọi bảng, head(3) và bounded values. Thêm context assembler theo câu hỏi: tìm entity, lấy bảng/cột ứng viên, bổ sung đường join tối thiểu, mô tả grain và kiểm tra khóa. Giữ catalog schema tổng quát nhỏ để không lọc mất bảng quan trọng. Không dùng chỉ vector top-k để cắt khỏi schema những đường join chưa khớp từ khóa.

Đề xuất context packet:
- question/asof/output contract;
- relevant runtime rules, ghi rõ chúng chỉ là trích dẫn và còn bản đầy đủ có thể đọc;
- selected tables/columns/types;
- một dòng là gì, candidate keys, null rates và unique counts;
- join candidates + cardinality/match-rate đo thật;
- giá trị entity đúng với câu hỏi và sample đa dạng;
- helper/procedure phù hợp;
- giới hạn/thiếu dữ liệu cần lưu ý.

Không biến inference thành đọc gold; không copy sample rows làm toàn bộ bảng.

### P1. Cho 9B khám phá dữ liệu có giới hạn

Thêm request tool/probe tách khỏi lượt sinh lời giải: describe_table, find_values, check_key, check_join, inspect_date_bounds. Local thực thi, chỉ gửi observation ngắn về model. Dùng schema JSON cho yêu cầu, budget 1-2 probe trước code và bound rows/bytes/time; chưa chốt giới hạn tối ưu.

Đây là khác với hiện tại: code có thể print rồi nhận stdout ở lượt sửa, nhưng phải tiêu một trong hai lượt code. Probe riêng có thể giảm code sai nhưng cũng thêm model call, cần đo PA và p95 latency.

### P2. Hợp đồng thực thi cho nghiệp vụ

Code phải đi qua primitive ledger/lot/delivery xác định grain, aggregate payment trước join, mask ngày đến hết ngày cuối, giữ chứng cứ totals trước/sau. Bổ sung role/keys từ runtime và audit; không đóng tên bảng shop vào helper. Gặp mapping chưa đủ bằng chứng thì fallback/abstain, không suy từ dữ liệu mẫu.

Schema mapping bằng LLM có thể đề xuất nhưng phải audit; không lấy mô tả do model đoán làm sự thật. Đây là hướng cần để mở sang doanh nghiệp chưa gặp.

### P3. Đa dạng lời giải có điều kiện

Chỉ cân nhắc một SQL/aggregation độc lập khi câu khó hoặc audit bất nhất. Không mặc định chạy 5 lần mọi câu, không bỏ phiếu chỉ trên giá trị, không cho code ghi đè metric audited vì confidence. Giữ cơ chế conservative vừa sửa; thêm candidate chỉ khi có kiểm tra chọn đáng tin và đủ thời gian.

## Thử nghiệm không overfit

Đóng băng code và định nghĩa metric trước đợt đánh giá. Bộ 100 và train đã được xem chỉ là development/regression, không là doanh nghiệp holdout sạch. Không thêm câu/đáp án test vào examples, metric store hay SOP. Bộ evaluate mới phải do nguồn/nhóm chưa tham gia chỉnh logic tạo, chia theo doanh nghiệp/schema/loại ngành. Synthetic perturbations kiểm invariants nhưng không thay thế độ đúng trên doanh nghiệp mới.

Ablation từng thay đổi: baseline current -> focused context -> bounded probes -> execution contracts; cùng model/seed/workers/token budgets. Báo PA, đúng/sai/abstain, coverage theo business/schema, p50/p95, tổng call/tokens, timeout, runtime/VRAM. Không chỉnh nhiều thứ rồi quy toàn bộ gain cho một kỹ thuật; không hứa tăng điểm theo paper model lớn.

Không thay GPU profile hoặc weights trong đợt research này. Chưa triển khai P0-P3, chưa có score mới.
