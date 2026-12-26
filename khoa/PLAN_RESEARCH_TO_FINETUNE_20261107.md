# Kế hoạch nâng chất lượng agent: từ bằng chứng nghiên cứu đến fine-tune

> **Cập nhật 14/11/2026:** đây là kế hoạch lịch sử. Trạng thái dữ liệu/policy mới:
> [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md).
> Việc đang dở cần Claude tiếp quản: [HANDOFF_MOLAB_TO_CLAUDE_20261114.md](HANDOFF_MOLAB_TO_CLAUDE_20261114.md).
> Round4 có6.610records/414steps; checkpoint Colab đã lưu0040. MoLab chưa xác nhận
> train thêm step hay checkpoint0050; lỗi hiện tại là hạ tầng/build CUDA.

Ngày khởi tạo: 07/11/2026. Cập nhật: 10/11/2026. Trạng thái: **LoRA v2 đã hoàn tất 250 step; test554 đã được chuyển thành nguồn train và đang chuẩn bị continuation 102-step**.
Tài liệu này cập nhật định hướng sau public base 0.560; các kế hoạch cũ mô tả 9B+4B hoặc cấm fine-tune không đại diện cho định hướng mới này.

> **Source of truth mới nhất:** [HANDOFF_CONTINUATION_20261110.md](HANDOFF_CONTINUATION_20261110.md). Các đoạn lịch sử bên dưới vẫn giữ để truy vết nhưng không được dùng để kết luận rằng collection còn đang chạy hoặc test554 còn là holdout.

**Cập nhật continuation 10/11/2026:** run `lora_v2_a100_20261109_111710_122053` đã hoàn tất 3.989 records/250 optimizer steps và có `adapter_final`. Collection 405 test residual hoàn tất 12/12 chunks; postprocess giữ 887 code replay đúng +331 intent đúng =1.218 records mới từ376 source. Dataset continuation cuối có1.618 records/725 source, gồm400 rehearsal; task 888 generation/269 repair/461 intent; SHA256 `12751fa47faf21a823a992e476a8768c8a79323c20545e25b66f8e1859c17623`. Train tiếp là run mới từ adapter_final bằng `--init_adapter`, A10080 BF16 LoRA, rank16, LR1e-5, grad accumulation16,1epoch≈102step. Test554 từ đây không còn là evaluation; validation631 chỉ là regression đã xem nhiều lần. Checkpoint250 chưa có eval được ghi nhận; phải eval checkpoint250 và continuation cùng source sau khi train.

**Cập nhật public 09/11/2026 — extended-fast guard v2:** file
`khoa/results/_diagnostic_extendedfast_guard_replay_v2_20261109/submission.jsonl`
(SHA256 `00df2632a84db97203bd26740ec3116cfb3650948c15e98b52fb8de6b019612b`)
đạt **0.476**, tăng **0.021** so với submission nguồn 0.455 (SHA256
`00ce1caa6fa9ac2d348f647ad98ac4f1df2b775fea79aff1513c16eab7c41f4b`).
Hai file chỉ khác 11/1000 dòng: 4 top-gross-profit, 4 growth-period, 1 non-prescription
revenue và 1 expiry lot-count đã chuyển **sai → đúng**; 1 câu import bị đọc nhầm thành
qty-sold chuyển **sai → abstain**. Kết quả `10*2 + 1*1 = 21` điểm trên 1000 xác nhận
leaderboard chấm **PA: đúng +1, abstain 0, sai -1**, không phải accuracy thuần.

Vì vậy phải hiệu chỉnh cách đọc các probe public cũ: với một probe phát hành `N` câu và
score `S`, đặt `D = 1000*S`; khi mọi câu phát hành chỉ có đúng/sai thì
`correct=(N+D)/2`, `wrong=(N-D)/2`. Không được tiếp tục coi `1000*S` là số câu đúng.
Ví dụ probe revenue-growth 60 câu được 0.048 nghĩa là 54 đúng/6 sai; probe profit 10
câu được 0.002 nghĩa là 6 đúng/4 sai; product-core 22 câu được 0.016 nghĩa là 19
đúng/3 sai. Bốn lỗi profit và bốn lỗi growth vừa sửa khớp chính xác các nhóm rò lỗi này.

**Cập nhật public tiếp theo 09/11/2026 — extended-fast guard v3/v4:**

| Replay | File | PA đã xác nhận | Thay đổi so với v2 | Diễn giải |
|---|---|---:|---:|---|
| v3 | `khoa/results/_diagnostic_extendedfast_guard_replay_v3_20261109/submission.jsonl` | **0.480** | 3 dòng | Một câu chuỗi tháng “luôn cao hơn” chuyển sang boolean đúng; câu so cùng tháng năm ngoái và câu `nhập zìa` chuyển abstain. Net `+0.004`. |
| v4 | `khoa/results/_diagnostic_extendedfast_guard_replay_v4_20261109/submission.jsonl` | **0.483** | 4 dòng | Giữ ba sửa v3, thêm câu “đều cao hơn tháng trước” thành boolean. Net `+0.007` so với v2, khớp ba sai→đúng và một sai→abstain. |

Mốc deterministic hiện hành là **v4 PA 0.483**. Không thay thế public agent 9B base PA 0.560: v4 chỉ là submission diagnostic fast-contract để tiếp tục bóc lỗi deterministic.

**Mở rộng 1.319 câu:** giữ log code base9B của300 câu cũ; thu intent/fast cho1.319 câu và sinh code bằng adapterv1 cho1.019 câu mới. Chia tối đa100câu/chunk, code100 chạy trước để benchmark, lưu từng mẫu và resume. Thu thập không đọcgold; sau đó xử lý riêng trênCPU, gold-match và replay, giữ unanswerable/literal/mơ hồ để review, giữ negative riêng; ghép dataset cũ theo provenance, cân bằngsource, warm-startvàeval460/full631. Chi tiết và cách chạy: [COLLECT1319_GUIDE.md](COLLECT1319_GUIDE.md). Chế độ intent-only chỉ quan sát khi fast-path hỗ trợ; chưa chạyGPU trong phiên này.

**Bàn giao SSH A10040:** template nhẹ và hướng dẫn nằm trong `ssh_collect1319_a10040/`; `tools/build_ssh_collect_bundle.py` tạo bundle gồm code, split, database train và script Linux, sau đó `tools/finalize_ssh_collect_bundle.py` tạo ZIP/checksum. ZIP sinh ra bị Git ignore vì khoảng123MiB và vượt giới hạn file GitHub. Model base được tải đúng revision ghi trong `train_config.json`; folder adapter v1 phải gửi riêng. Kết quả chỉ được hậu xử lý khi `collection_status.json` là `completed`.

**Triển khai 08/11:** đã sửa chuẩn hóa compare_filters rỗng có giới hạn, một lượt retry intent có điều kiện, và ưu tiên probe trong RequestGate với giới hạn burst để tránh bỏ đói code. Dataset sạch thử nghiệm `training/pilot_v2_experimental_clean`: 462 records v1 + 300 intent train + 1 unanswerable coverage đã replay/kiểm fixture; 44 unanswerable còn chờ. Prompt inference cũ có ví dụ câu trùng validation/test; đã loại ví dụ cố định khỏi intent SFT mới nhưng validation vẫn không hoàn toàn sạch. Trainer có warm-start `--init_adapter`; gói chẩn đoán39, trainv2 và eval631 được chuẩn bị nhưng chưa chạy GPU. Cách chạy và hạn chế: [LORA_V2_A100_GUIDE.md](LORA_V2_A100_GUIDE.md).

**Quyết định mới sau audit từng câu (08/11):** chưa chạy lại full631base trênA10040 ngay. [Phân tích hồi quy và thứ tự triển khai](analysis/lora_followup_priorities_20261108.md) cho thấy10/13câu hồiquy không cótimeout ởlượtadapter; lỗiintent vàcandidate sai tươngquan cần được xửlý trước. Ưutiên CPUaudit/fixture chointent, patchprobequeue độc lập, thí nghiệm nhỏ trênregression+control, bổsungtraincases intent/unanswerable rồi mớiwarm-startv2. Khuyến nghịfullbase cùngGPU ởphần cũ bên dưới nay là đối chứng tùychọn, không còn làbước bắtbuộc tiếp theo. Chưa áp patchinference hoặctrainv2 trong nhiệm vụphân tích này.

**Kết quả mới nhất:** [phân tích eval A10040 và kế hoạch vòng2](analysis/lora_eval_a10040_20261108_082420_433359.md). Full631:592đúng/6sai/33abstain,PA0.928685 so vớibase0.922345. Nhóm139IDcode cố định:104đúng/6sai/29abstain,PA0.705036 so với0.647482. Lợi ích nhómcode bị bù trừ một phần bởi4câu fastcũ nayabstain. Trên115câu cùng thực sựsinhcode, candidateđúng195→211/345slot nhưng oracle92→91/115câu; chưa chứng minh tăng độ phủ bài khó. BaselineG4 vàadapterA10040 khácprofile, timeout25→56events; bướcGPUtiếp theo là base trêncùngA10040 để đối chứng. Datasetv1 thiếuunanswerable; ưu tiên bổ sungtraincasesđãkiểmchứng, bảo toànintent. Có thể train tiếp từbasepinned+adapter_final, nhưng cần thêm chế độwarm-start; `--resume` hiện tại chỉ dànhlượtngắt, không tựtrain thêm saucheckpoint0029đãxong.

## 1. Quyết định chính và căn cứ thực nghiệm

Giữ base 0.560 làm đối chứng. Ưu tiên nâng chất lượng chương trình và dữ liệu huấn luyện của 9B; giữ 3 slot, tối đa 2 lần sửa mỗi slot. Chưa mở lại 4B và chưa thay vote bằng selector chưa được đánh giá.

| Bản đã nộp | PA người dùng báo | Ý nghĩa cho kế hoạch |
|---|---:|---|
| Base | **0.560** | Mốc tốt nhất trong các bản đã báo |
| Fast/direct only | 0.421 | 451 câu trả lời, suy ra 436 đúng / 15 sai |
| Code paths only | 0.139 | 285 câu trả lời, suy ra 212 đúng / 73 sai |
| Rescue code2 | 0.539 | Thêm 57 đáp án nhưng chỉ 18 đúng / 39 sai |
| Base guard code2 | 0.541 | Rút 27 đáp án, làm mất 23 đúng để tránh 4 sai |
| Pair SQL + decomposition | 0.509 | Siết theo hai family chưa cải thiện PA |
| Abstain → SQL | 0.459 | 191 câu thêm chỉ 45 đúng / 146 sai |
| Mixed intent/code min2 | 0.520 | 810 trả lời: suy ra 665 đúng / 145 sai / 190 abstain |

Các phép suy ra dùng PA=(C−W)/1000, C+W=số trả lời. Public không có gold theo ID. Điểm mixed min2 là thông tin người dùng báo sau bảng điểm cũ; hiện được ghi thêm trong kế hoạch này, chưa đồng bộ bảng điểm cũ.

Fast/direct precision 96.67%; code/fast+code precision 74.39%. Nhóm có code chứa 73/88 lỗi của base. Đây là phân nhóm theo path cuối, không chứng minh mọi đáp án trong nhóm do code tạo ra. Hai loại lỗi cần tách: không sinh được chương trình đúng, và đã có đáp án đúng nhưng chọn sai/abstain.

Không tiếp tục lấy số vote làm đại diện xác suất đúng: các slot dùng chung 9B, context và helpers nên có thể sai tương quan. Các kết quả nới vote vừa qua không cải thiện điểm trên public này.

## 2. Xếp mức ưu tiên nghiên cứu

Ưu tiên theo ba tiêu chí: chất lượng bằng chứng phản biện; độ gần bài toán; khả năng triển khai với 9B/G4 và ngân sách inference. Danh tiếng hội nghị không tự chứng minh một thành phần sẽ hữu ích ở đây. Không so trực tiếp EX/accuracy của BIRD hoặc DataBench với PA của cuộc thi này.

| Nghiên cứu và nguồn chính | Mức bằng chứng / độ phù hợp | Thành phần áp dụng | Thứ tự |
|---|---|---|---|
| [SENSE — ACL 2024, main long paper](https://aclanthology.org/2024.acl-long.425/) | Hội nghị uy tín; sát nhu cầu huấn luyện text-to-code, nhưng nhiệm vụ gốc là SQL | Dữ liệu lời giải chất lượng, khai thác lỗi của model để học; SFT trước preference learning | Cao |
| [OmniSQL — PVLDB 18(11), 2025](https://www.vldb.org/pvldb/vol18/p4695-li.pdf) | Nghiên cứu cơ sở dữ liệu uy tín; mạnh về đa dạng schema và dữ liệu tổng hợp | Sinh bài có chương trình tham chiếu trên nhiều schema; lọc và kiểm chứng | Cao, lấy phương pháp, không sao chép quy mô 2.5M |
| [TeleAI — SemEval 2025 Task 8](https://aclanthology.org/2025.semeval-1.240/) | Workshop/shared task; đứng đầu hai subtasks theo paper; rất gần QA bảng và output có kiểu | Schema kèm nghĩa, liên kết câu hỏi với cột/giá trị, context tập trung | Cao, trước train |
| [Distilled Test Suites — EMNLP 2020 main](https://aclanthology.org/2020.emnlp-main.29/) | Hội nghị uy tín; nền tảng kiểm tra ngữ nghĩa chương trình | Kiểm trên nhiều trạng thái dữ liệu để giảm nhãn đúng do trùng đáp án tình cờ | Cao, nền tảng dữ liệu |
| [LG AI Research & KAIST — EHRSQL 2024 / ClinicalNLP](https://aclanthology.org/2024.clinicalnlp-1.61/) | Workshop đạt kết quả đứng đầu; lĩnh vực khác nhưng sát yêu cầu biết khi nào không trả lời | Học câu không đủ dữ liệu và hiệu chỉnh quyết định trả lời | Cao cho answerability, không bê ngưỡng entropy |
| [CHASE-SQL — ICLR 2025](https://proceedings.iclr.cc/paper_files/paper/2025/file/974ff7b5bf08dbf9400b5d599a39c77f-Paper-Conference.pdf) | Hội nghị uy tín; sát bài toán nhiều candidate | Grounding, generator đa dạng, sửa theo execution, selector được train | Selector sau khi đo khoảng cách oracle |
| [XiYan-SQL — bản preview được đối chiếu](https://arxiv.org/abs/2411.08599) | Nguồn tác giả; bản dẫn ở đây là arXiv, không gán nhãn conference main | M-Schema, ví dụ tương đồng cấu trúc, phối hợp SFT/ICL, selector được train | Bổ trợ context và retrieval; chưa cần nhiều model |
| [ExCoT-DPO — Findings of ACL 2025](https://aclanthology.org/2025.findings-acl.982/) | Bài phản biện thuộc Findings, khác main track; sát preference từ thực thi | DPO bằng cặp lời giải đúng/sai có kiểm chứng | Sau SFT, không làm ngay |
| [ScottyPoseidon — SemEval 2025 Task 8](https://aclanthology.org/2025.semeval-1.285/) | Workshop gần bài toán và tài nguyên nhỏ | Tham khảo sinh code với execution feedback, giữ hệ thống gọn | Đối chứng cho việc không tăng số agent vô điều kiện |

Việc dùng kiểm thử biến đổi dữ liệu cho nghiệp vụ bán hàng, chia tập theo doanh nghiệp và cấu hình LoRA dưới đây là **thiết kế đề xuất cho repo**, không phải kết quả đã được các paper chứng minh trên bài này.

## 3. P0 — Đóng băng đối chứng và xây phép đo đúng

**Làm trước mọi lần train.**

**Cập nhật 07/11/2026:** đã tạo split cố định tại `training/splits_v1` bằng `khoa/tools/build_business_splits.py` (seed 20261107, 100.000 assignment trials): train 18 doanh nghiệp/1815 câu, validation 6/631 câu, test 6/554 câu. Không trùng business ID hoặc question ID. Manifest ghi 212/2283 normalized template xuất hiện xuyên split, nên đây là business holdout, không phải template holdout hoàn toàn sạch. Bước kế tiếp là chạy baseline9B trên validation; chưa được mở test nội bộ.

**Cập nhật extended-fast:** đã route CPU trước khi mở gold và tạo `training/extended_fast_v1`. Train có 496/1815 direct, đúng 496 sai 0, còn 1319 residual. Validation có 171/631 direct, đúng 171 sai 0, còn 460 residual; kiểm tra chéo bằng `Agent.solve` cho 171/171 đúng và 0 model events. Vì vậy baseline9B chỉ cần chạy 460 validation residual rồi ghép 171 direct để evaluate đủ 631. Pool tạo 200 training records chỉ lấy từ 1319 train residual.

Theo yêu cầu sau đó, test cũng đã được mở và route vào artifact riêng `training/extended_fast_test_v1`: 149/554 direct, đúng 149 sai 0, còn 405 residual; kiểm tra chéo Agent đạt 149/149 với 0 model events. Vì gold test đã được mở để audit, tập 554 từ đây chỉ còn là regression, không còn là holdout cuối chưa xem. Tổng ba split có 816/3000 direct, đúng 816 sai 0; residual còn 2184 câu.

**Cập nhật pilot pool:** đã tạo `training/train_pilot_pool_v1` gồm 300 câu từ 1319 train residual, không dùng output/log model để chọn. Pool giữ toàn bộ 86 hard, 39 unanswerable và các category residual có tối đa 12 câu; quota output là 96 number, 50 percent, 45 list, 40 date, 30 string, 39 unanswerable. Pool phủ 18 doanh nghiệp (12–23 câu/business), 294 normalized template/300 dòng, không trùng validation/test. Boolean và table không còn trong residual vì 27 câu train thuộc hai loại này đều đã được direct contract giải đúng; coverage cho schema mới phải bổ sung bằng fixture/synthetic được kiểm chứng. Bước tiếp theo là chạy pipeline9B trên chính 300 câu để thu candidate, chưa gọi 300 câu này là training records.

**Cập nhật G4 pilot760:** đã đóng gói `khoa/drive_upload_g4_pilot760_v1/khoa` (~1.10 MiB, không ZIP/model/tables) và notebook `colab_pilot760_g4_9b.ipynb`. Một server9B chạy validation460 full flow trước, rồi train300 `code_only`; dùng chung restore, warmup, staged data và precache. Profile giữ 8 workers/KV64 GiB đã được public1000 kiểm chứng, không chạy hai process đồng thời và bỏ smoke inference trùng lặp. Post-analysis tự ghép 171 direct vào validation để tính đủ631, đồng thời báo oracle/family trên train để lọc khoảng200 records. Hướng dẫn: `khoa/PILOT760_G4.md`.

**Sửa startup 08/11/2026:** run `pilot760_g4_9b_20261107_165207_203906` nạp9B thành công (81.97GiB), nhưng warmup code sinh chuỗiPython chưa đóng. Đã sửa prompt fenced code và thêm tối đa2 retry riêng cho output validation trong timeout gốc; request/CUDA lỗi vẫn fail ngay. Gói mới `khoa/drive_upload_g4_pilot760_v2/khoa`; với Drive có v1 chỉ cần thay `warmup_servers.py` và resume run đã dừng trước inference. Chưa có kết quảGPU sau bản sửa.

- Lưu manifest base: source snapshot/hash các file, model revision, prompts, helpers, dependency lock, profile G4, seed, input/output hashes. Git HEAD một mình chưa đủ vì worktree hiện có nhiều thay đổi chưa commit.
- Giữ nguyên file submission base và log gốc. Không dùng public output/điểm tổng làm nhãn đúng sai từng câu.
- Xây báo cáo candidate: mỗi slot lần đầu/lần sửa, compile/runtime/shape error, đáp án, family, thời gian, bằng chứng schema và kết quả so gold chỉ ở bước đánh giá offline.
- Trên dữ liệu có gold, đo PA toàn pipeline, precision/coverage, PA trên tập câu cần code cố định, đúng của từng family, tỷ lệ ít nhất một candidate đúng (oracle), chọn đúng khi oracle có đáp án, false-unanswerable và lỗi theo kiểu output/ngành.
- Tách abstain do thiếu bằng chứng, bất đồng, hết thời gian, sandbox/runtime. `unanswerable` là một dự đoán có thể đúng/sai; `abstain` là không đưa đáp án, không được gộp hai nhãn.

Kiểm tra trực tiếp train hiện tại: **3,000 câu / 30 doanh nghiệp**, nhãn có đáp án nhưng không có trường chương trình SQL/Python chuẩn.

| Output | Số câu |
|---|---:|
| number | 1884 |
| percent | 578 |
| list | 193 |
| date | 145 |
| string | 88 |
| unanswerable | 70 |
| boolean | 23 |
| table | 19 |

Chia đề xuất theo doanh nghiệp: khoảng 18 train / 6 validation / 6 test nội bộ; chọn danh sách bằng seed và độ phủ ngành/output, không bằng điểm model. Số câu chính xác sẽ được xuất trong manifest. Cụm paraphrase, bài tổng hợp và các phiên bản biến đổi của cùng câu gốc phải thuộc cùng partition. Nếu template lặp qua doanh nghiệp, báo overlap và bổ sung stress suite template mới; không tuyên bố đã loại mọi template trùng.

Tập 100 v1/v2 và 99 code đã xem là regression. Train3000 cũng đã được dùng audit/phát triển rule: chia lại không tạo holdout hoàn toàn sạch cho toàn hệ thống. Test theo doanh nghiệp chỉ là holdout cho các bước học mới; bổ sung schema/template mới và ghi rõ giới hạn. Không loại doanh nghiệp train rồi vẫn dùng few-shot của chính doanh nghiệp đó trong evaluation.

**Đầu ra dự kiến:** `training/splits_v1/manifest.json`, `analysis/codepath_error_inventory_v1.json`, `analysis/baseline_frozen_v1.json`. Đây là tên file sẽ triển khai, chưa có sẵn.

**Nghiệm thu:** không trùng source lineage train/val/test; inference không đọc answers; báo cáo đủ mọi output, các ô ít mẫu ghi số lượng thay vì kết luận mạnh. Công cụ `build_calibration_split.py` cũ chỉ chọn round-robin câu có vẻ cần code, chưa thay thế được split doanh nghiệp này.

## 4. P1 — Cải thiện context và kiểm tra có bằng chứng, trước fine-tune

Theo TeleAI và XiYan, bổ sung phần còn thiếu vào manifest/profiler hiện có; không xây lại toàn bộ agent.

1. Packet theo câu hỏi: bảng/cột liên quan, datatype thật, đơn vị, grain, khóa/join cardinality, status values, quy tắc thời gian/as_of_date, ghi rõ nguồn README/rulebook hay giả thuyết.
2. Giữ catalog tổng và khả năng probe thêm để schema filtering không làm mất bảng thanh toán, hoàn hàng, giá vốn hoặc lịch sử tồn.
3. Retrieval 2–3 ví dụ đã kiểm chứng từ **train partition**, theo phép toán/grain/output và cấu trúc câu hỏi sau khi che tên thực thể; không ưu tiên cùng tên thuốc/sản phẩm. So với không retrieval để đo tác dụng riêng.
4. Từ lỗi log, ưu tiên SQL date-vs-string, NULL, scalar nhiều dòng/cột, list/table format và kwargs/helper contracts. Không sửa bằng cách bắt lỗi rồi trả 0 hoặc list rỗng.
5. Sửa ngữ nghĩa khi có vi phạm kiểm được: join nhân bản, thiếu cột được yêu cầu, thiếu giá vốn, kỳ ngày sai. Không tự sửa một chương trình chạy được chỉ vì model khác nói không thích.

Giữ 3 family SQL, decomposition, Pandas để đối chứng; không đổi số slot, vote và prompt tất cả cùng một lần. Sửa tối đa 2 lần/slot trong deadline hiện có; feedback mới phải dùng cùng ngân sách, không âm thầm thêm vòng.

**Các phép kiểm tổng quát cần có:** lọc kỳ dạng [start, end), hóa đơn so với dòng hàng, join một-nhiều, hoàn/hủy, tiền thu so với doanh thu, thiếu giá vốn, tồn snapshot so với ledger, null so với zero, ties của top-k, đơn vị và làm tròn, shape table/list.

**Nghiệm thu:** test CPU/integration cho lỗi đã biết; chạy paired cùng câu/seed/model với baseline. Không gọi giảm runtime error là tăng accuracy. Chọn context mới chỉ khi PA và tỷ lệ candidate đúng có lợi, không làm mất hỗ trợ output hiếm; nếu chưa có lợi thì giữ context cũ cho pilot train.

## 5. P2 — Xây dữ liệu SFT có thể tin được

Mục tiêu đầu tiên **1,000–3,000 training records đã lọc**, không phải 1,000–3,000 câu gốc độc lập. Con số200 ban đầu là mốc thử quy trình, không phải giới hạn dataset. Theo quyết định mới, xét toàn bộ300 câu nguồn và giữ tối đa mọi record đạt chuẩn; cân bằng trọng số theo câu nguồn và family, không cắt về200 tùy ý. Chỉ mở rộng khi kiểm chứng đạt; không cố đạt số lượng bằng cách giữ nhãn nghi ngờ.

**Trích dữ liệu 08/11/2026:** `training/pilot_records_v1` đã trích551 lời giải khớp gold từ runpilot760. Có473 record provisional từ215 câu nguồn (339 generation,134 repair),78 record cần review và744 negative/error attempts. Toàn bộ473 được đưa qua replayCPU. File `replay/sft_replayed.jsonl` chỉ giữ các record replay thành công và bổ sung system contract do HTTP client nối lúc inference; artifact trích ban đầu giữ prompt tầngAgent. `source_weight` cộng thành1 cho mỗi câu nguồn; trainer phải hỗ trợ sampler/loss weighting. Không đưa validation/test vào dataset. Khớp gold và replay trên database gốc chưa chứng minh đúng ngữ nghĩa; record unanswerable, literal output và ghép request chưa chắc chắn giữ riêng để kiểm chứng.

**Replay kết thúc:**462/473 record tái tạo đúng (333generation,129repair) từ212câu;11recordSQL còn lại đều lỗi parser ởlocalDuckDB1.5.6, trong khiColab dùng2.0.0. Giữ11record để kiểm lại cùngenvironment thay vì kết luận sai nghiệp vụ. Dataset thí nghiệm hiện tại là `training/pilot_records_v1/replay/sft_replayed.jsonl` (462record), không có trần200. Phê duyệt semantic vẫn chưa hoàn tất;78record cầnreview được giữ riêng. Chưa chạyfine-tune.

Nguồn A: câu có gold thuộc train partition. Sinh 3 candidate bằng đúng schema, API helper và output format production. Lưu cả chương trình lỗi và feedback; candidate ra đúng đáp án chỉ là điều kiện đầu tiên.

Nguồn B: bài tổng hợp có reference program trên database train hoặc schema tổng hợp mới. Đa dạng ngành và cách tổ chức bảng, không chỉ thay tên sản phẩm trong một template. Có thể dùng mô hình teacher mạnh hơn để soạn lời giải nếu thể lệ/điều kiện dữ liệu cho phép; teacher không thay thế phép kiểm.

Nguồn C: bài thiếu thông tin có chứng cứ: thiếu giá vốn, không có thuộc tính chuyên môn nhân viên, thiếu mốc thời gian hoặc quan hệ cần thiết. Kèm cặp đủ-thiếu dữ liệu để tránh model học từ chối quá nhiều. Một lookup không tìm thấy chưa chứng minh toàn bộ database không có dữ liệu.

Quy trình duyệt mỗi record:

1. Khóa partition, source ID và hash trước khi sinh; ghi teacher/model/prompt/helper version.
2. Chạy đúng sandbox hiện tại; không có code hardcode đáp án, ID doanh nghiệp hoặc đọc file answers.
3. So kết quả bằng evaluator thật: type, rounding, order/shape theo contract. Không tự biến table thành scalar để khớp.
4. Kiểm nghiệp vụ bằng reference đã review hoặc fixture có đáp án dựng độc lập; không lấy chính helper đang bị nghi sai làm oracle duy nhất.
5. Với phép biến đổi có quan hệ kỳ vọng xác định, thử đảo dòng, đổi ID nhất quán, thêm giao dịch ngoài kỳ, nhiều dòng/một hóa đơn, thiếu giá vốn, ties. Không giả định mọi phép biến đổi đều giữ nguyên đáp án: ví dụ top-k và distinct có quy luật riêng.
6. Chỉ giữ chương trình đúng qua kiểm định. Record không đủ kiểm chứng để vào tập chờ, không ép nhãn positive. Lưu failures đã xác định để train repair/preference sau.

Tỷ lệ lấy mẫu ban đầu đề xuất: 60% sinh chương trình, 25% sửa lỗi, 15% answerability/format. Đây là giả thuyết cho pilot; điều chỉnh theo số record kiểm chứng và lỗi trên validation, không nhân bản hàng loạt 19 câu table để tạo cảm giác đủ dữ liệu. Bổ sung fixture table/boolean/date/list riêng và báo số source độc lập.

Input SFT dùng packet production. Target gồm code hoặc JSON theo route; có thể thêm kế hoạch tính toán ngắn kiểm chứng được. Không bắt model học đoạn giải thích dài hoặc train chỉ cặp question → con số đáp án.

**Đầu ra dự kiến:** `training/data_v1/{sft,repair,preferences_pending}.jsonl`, `provenance.json`, `quality_report.json`. Tập validation/test và nhãn gold không đi vào retrieval index hoặc file SFT.

## 6. P3 — Pilot LoRA cho 9B, trước khi train lớn

**Eval A10040:** gói `khoa/drive_upload_lora_eval_a10040_v1/khoa`, notebook `colab_lora_eval_a10040.ipynb`, hướngdẫn `khoa/LORA_EVAL_A10040.md`. Override eval một9BBF16: KV10GiB, limit34GiB, reserve4GiB,4worker/inflight,6seq,prefill2048,context32768. Mergeadapter trênGPU rồi process thoát trướcvLLM. Giữ nguyên prompt/slot/vote/repair và360s/câu, trần lượt6h. Khác GPU/concurrency so với baselineG4 nên cần phân biệt timeout với lỗi chất lượng. Không thay profilehai model cũ; không resume rung4 sangA100 vì hash/config khác. Chưa đoGPUthật.

**Kernel cho run train sau:** đã bổ sung installer riêng (FLA0.6.0/fla-core0.6.0/causal-conv1d1.7.0), constraint không nâng Torch/Triton và preflight CUDAforward/backward kiểm cả implementation thật của Transformers. Notebook A100 mới bắt buộc `--require_fast_kernels`, không chạy fallback im lặng. Chưa benchmarkGPU; không cần bỏ adapterpilotđãtrain. EvalG4/vLLM giữ môi trường riêng, không cài các trainingkernels vào đó.

**Cập nhật 08/11/2026 — train xong, chuyển sang evaluation:** notebook trong `khoa/results/lora_a100` ghi run `lora_a100_20261108_023203_335385` hoàn tất BF16LoRA trên A10080:462/462record,212source,29step,18973giây (~5h16),43.28Mtrainable parameters. Smoke backward mẫu27317token dùng44.12GiBpeak; adapter save/reload forward thành công. Log xác nhận thiếu `causal_conv1d` và `flash-linear-attention`, đang fallbackPyTorch. Không train lại chỉ vì chậm, không suy PA từtrainloss. Folderlocal chỉ cónotebook/output, không cóweights. Bước kế tiếp đã có gói `khoa/drive_upload_lora_eval_g4_v1/khoa` (~1MiB, khôngZIP), hướng dẫn `khoa/LORA_EVAL_G4.md`. Restorebase pinrevision→mergeadapterBF16trênSSD→smoke20→full631→pairedanalysis. Merge áp dụng cảintent, vì thế kiểm lại171direct cùng460residual, báo riêng139codeID cố định theo baseline. Không tuyên bố adapter chỉ ảnh hưởng code. Prompt/helper/vote/thinking không đổi, hashsourcekhớp snapshotbaseline; gold chỉ dùng sau inference. Chưa chạy evaluationGPU thật.

**Code A100 đã chuẩn bị 08/11/2026:** `khoa/train_lora_a100.py`, gói `khoa/drive_upload_lora_a100_v1/khoa/lora_a100` (~9.29MiB, khôngZIP). Dataset462record được táchcontext trùng và phục hồi đúngSHA256 trênColab. A10040 chọnQLoRA NF4, A10080 chọnBF16LoRA; rank16/alpha32/dropout0.05, mộtepoch, gradaccum16, LR5e-5. Trainer chỉ tínhloss trêncompletion, chỉ tạoassistantlogits, cân bằngsource, kiểmbackward mẫu dài nhất vàsavestate/adapter/loadlại. Đây là thiết kế đã kiểmCPU, chưa benchmarkGPU; không bảo đảmfit trước smoke. Record vượt32768token được báo vàloại, khôngtruncate. Hướng dẫn: `khoa/TRAIN_LORA_A100.md`. Phầnserveadapter vàđánh giá lạivalidation cần được thực hiện sautraining; chưa tích hợp vào vLLMbaseline.

Một backbone 9B, adapter cho **generation + repair**, ưu tiên giữ model nền cho normalize/intent ở thử nghiệm đầu. Khi có hỗ trợ adapter theo request, bật adapter chỉ ở code/repair; cần kiểm tra tương thích chính xác checkpoint và serving stack. Nếu không hỗ trợ, dùng mô hình đã merge và đo lại cả fast intent; không mặc định fast giữ nguyên vì code không đổi.

Thiết lập khởi đầu đề xuất, chưa benchmark: BF16 LoRA nếu bộ nhớ đủ; rank16, alpha32, dropout0.05, learning rate5e-5, effective batch16, microbatch1, một epoch cho pilot. Target module phải kiểm theo architecture thực tế; không áp cấu hình Qwen2.5 một cách máy móc cho checkpoint hiện tại.

Sequence length chọn theo phân bố token packet, khởi đầu thử 8K với các mẫu vừa; long-context bucket đánh giá riêng và mở lên 16K nếu cần. Không cắt mất schema/rulebook để ép fit. QLoRA là phương án nếu đo thấy LoRA vượt bộ nhớ, không phải mặc định tốt hơn về chất lượng.

Trên G4: dừng server inference trước training, giải phóng KV cache; benchmark forward/backward 20–50 steps, lưu checkpoint, reload và chạy sandbox smoke. Ghi peak VRAM, tokens/s, effective tokens/epoch rồi mới ước lượng thời gian toàn bộ. Không lấy VRAM inference hoặc thời gian public1000 suy ra chi phí training.

Chạy đúng hai đối chứng đầu: base9B với context đã chọn và SFT9B cùng context, cùng slot/seeds/ngân sách. Nếu kiểm thử context thất bại, cả hai dùng context base.

**Nghiệm thu pilot:** adapter reload được, parse/helper/runtime không hồi quy; candidate accuracy và PA validation cải thiện. Tiêu chí vận hành đề xuất để đáng mở rộng: tăng khoảng 0.02 PA trên tập code cố định, không giảm PA toàn bộ và không làm hỏng nhóm fast/output hiếm. Đây là ngưỡng quyết định thử nghiệm, không phải cam kết tăng public. Báo số câu thay đổi và khoảng bất định bằng bootstrap theo doanh nghiệp; tập nhỏ không đủ bằng chứng thì mở evaluation trước khi chọn.

## 7. P4 — Học chọn candidate và abstain nếu oracle cho thấy còn dư địa

Chỉ làm sau khi đo lại: có bao nhiêu câu ít nhất một candidate đúng nhưng base chọn sai hoặc abstain? Nếu đa số lỗi là cả 3 candidate đều sai, quay lại dữ liệu/generator.

Theo CHASE/XiYan, selector cần được train. Bước rẻ trước: mô hình nhỏ trên execution features, kiểm bằng split doanh nghiệp; sau đó mới so với selector ngôn ngữ/adaptor9B nếu cần hiểu sâu ngữ nghĩa.

- Features: số family độc lập, tỷ lệ repair, null/shape/grain violation, grounding/status evidence, metric/code agreement; không dùng gold hoặc ID doanh nghiệp như đặc trưng để nhớ câu.
- Dữ liệu selector lấy candidate do generator tương ứng sinh; ưu tiên out-of-fold theo doanh nghiệp để không chỉ thấy lời giải mà generator đã học thuộc.
- Cặp đúng-sai phải có nhãn đã kiểm chứng. Trường hợp cả hai đúng/cả hai sai giữ riêng, không ép một winner giả. Shuffle vị trí và tên family để kiểm positional bias.
- Nếu học chọn giữa SQL/Pandas/metric, đây là mở rộng của CHASE, không gọi là tái hiện nguyên bản.
- Tách xếp hạng candidate và quyết định có trả lời. Selector phải có lựa chọn từ chối khi tất cả yếu; top-ranked không đồng nghĩa đúng.
- Hiệu chỉnh threshold trên validation theo PA. Với +1 đúng/−1 sai/0 abstain, giá trị kỳ vọng trả lời là 2p−1, dương khi p>0.5; điều này chỉ dùng được nếu p đã được hiệu chỉnh, không lấy confidence do LLM tự nói làm xác suất.

Chạy selector ở chế độ chỉ ghi quyết định trước; replay candidate cố định để so PA với base. Đo riêng nhóm base đã trả lời và nhóm base abstain. Chỉ thay chính sách khi lợi ích ngoài mẫu có bằng chứng; chưa mở lại 4B chỉ để có người bỏ phiếu thứ tư.

## 8. P5 — DPO và mở rộng, chỉ sau các mốc trên

SENSE và ExCoT-DPO là cơ sở thử preference learning từ execution. Tạo cặp cùng input: chương trình đúng vs chương trình sai nhưng chạy được, đặc biệt sai grain/trạng thái/kỳ ngày/NULL. Trường hợp không đủ reference để xác định sai không được làm rejected chỉ vì khác đa số.

So SFT với SFT+DPO trên cùng split; giữ bản SFT nếu DPO tăng từ chối hoặc giảm output hiếm. Không triển khai đồng thời DPO, đổi vote và đổi số slot. RL/GRPO để sau cùng khi reward không bị khai thác bằng hardcode, trả rỗng hoặc abstain mọi câu; hiện chưa có bằng chứng cần ưu tiên khoản này.

## 9. Thứ tự giao việc và các điểm dừng

| Mốc | Việc phải giao được | Điều kiện đi tiếp |
|---|---|---|
| 1 | Baseline manifest, split doanh nghiệp, bảng lỗi/candidate | Không leakage mới, evaluator và coverage rõ |
| 2 | Context/repair patches + paired evaluation | Chọn context bằng validation; có thể giữ context base |
| 3 | 200 record pilot + kiểm chứng + trainer smoke | Mẫu sạch, train/reload chạy đúng |
| 4 | 1K–3K record lọc + một vòng SFT9B | Có cải thiện candidate và PA, đánh giá cả fast |
| 5 | Selector chạy thử trên log nếu oracle gap đủ | Cải thiện PA ngoài mẫu, đặc biệt nhóm abstain |
| 6 | DPO nếu còn lỗi semantic có cặp đáng tin | Thắng SFT với cùng điều kiện |
| 7 | Test nội bộ đã khóa và một lần public1000 | Artifact/config đã khóa, đủ latency/VRAM |

Test nội bộ chỉ mở khi đã chọn cấu hình. Nếu dùng lỗi test để sửa tiếp, chuyển nó thành regression và ghi rõ; không tiếp tục gọi nó là holdout mới. Đánh giá residual code dùng danh sách câu cố định, đồng thời chạy end-to-end để tránh tăng điểm bằng cách đổi câu nào được gọi là code path.

Trước triển khai cuối, kiểm serving offline và bộ nhớ trên phần cứng BTC, không lấy kết quả fit G4 làm bằng chứng fit GPU32GB. Xác nhận thể lệ về dữ liệu/teacher/model trước khi dùng nguồn ngoài. Không có bước nào cần API ngoài lúc thi.

Tất cả script xử lý mới phải log **[đã xử lý/tổng]**, có resume theo hash cấu hình và không trộn output cũ/mới. Upload Colab chỉ gồm code/config/adapter hoặc checkpoint cần thiết; tái sử dụng assets và database trên Drive, không đóng ZIP.

## 10. Những gì chưa được chứng minh

- Chưa có bằng chứng fine-tune sẽ vượt 0.560; đó là thí nghiệm cần làm sau khi dữ liệu đạt chuẩn.
- Dev99 có nhãn và kết quả tốt không đại diện cho public/private; public không có nhãn theo ID để xác định 73 lỗi cụ thể.
- Chương trình cùng ra một đáp án trên một database chưa chứng minh cùng đúng ngữ nghĩa.
- Không có bộ công thức ngoài nào thay thế hoàn toàn README/rulebook và cách hạch toán của từng ngành.
- 3 slot hiện tại là thiết kế của repo, không phải bản sao hoàn toàn CHASE-SQL hay XiYan-SQL.

Việc nên bắt đầu ngay khi triển khai: **P0 và pilot dữ liệu P2**, với P1 chỉ bổ sung các khoảng trống đã đo được. Mục tiêu của vòng đầu là có phép đo đáng tin và một adapter9B nhỏ chứng minh được lợi ích, trước khi tăng độ phức tạp hệ thống.
