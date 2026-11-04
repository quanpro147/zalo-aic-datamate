> Bản lưu trước khi bàn giao Claude ngày 2026-11-03. Chỉ để tra lịch sử; đọc HANDOFF.md hiện hành ở thư mục khoa/ để tiếp tục.

# Cải thiện độ tin cậy và cấu hình H200 riêng

> **Run H200 mới nhất đã hoàn tất (2026-11-03): 100/100 câu, 69 đúng / 9 sai / 22 abstain, PA 0.60**, inference 1408.891 giây. Peak VRAM 29.19/17.26 GiB; hai server đã dừng. Có 6 lỗi runner, probe 34/50 lượt hoàn tất (16 lỗi contract số cột), **0 execution dùng checked tools**. Chưa thể quy mức tăng PA cho tools. Chi tiết và ưu tiên tiếp: [báo cáo run mới](../../analysis/h200_context_tools_probe100_20261103.md). Các mốc “chưa chạy model thật” bên dưới mô tả trạng thái trước run này.

## Tiến độ ba hướng (2026-11-03)

Đã triển khai context khóa/grain/join có đo đạc, tools có hợp đồng và probe trước sinh code; đây không còn chỉ là đề xuất. Thiết kế, giới hạn và cách chạy: [CONTEXT_TOOLS_PROBE.md](../../CONTEXT_TOOLS_PROBE.md). **146/146 CPU tests đạt**, mock100 hoàn toàn synthetic **0 lỗi**; chưa có điểm model thật của bản mới. GPU/Colab/H200 giữ nguyên. Candidate độc lập chưa triển khai trong đợt này.

Cập nhật 2026-11-03. Mọi source/report tại khoa/. Không fine-tune, không thêm few-shot từ câu sai, không thêm tên shop/ID/đáp án vào inference. Không sửa theo public.

## Cấu hình

| Thiết lập | H200 | Colab A100 giữ nguyên |
|---|---:|---:|
| KV 9B | 11 GiB | 6 GiB |
| KV 4B | 8 GiB | 1.5 GiB |
| Workers / inflight / sequences | 6 / 6 / 6 | như cũ |
| Context / prefill | 32768 / 2048 | như cũ |

H200 chỉ sửa remote/remote_ops.sh. BF16; guard dừng khi một model chạm 30 GiB, chỉ tính process family của mình. Giữ extra KV 9B cho prefix cache; không suy ra concurrency thực từ capacity cache: max_num_seqs vẫn 6. KV 4B mới đủ sáu context đầy đủ và phần dự phòng prefix.

Smoke GPU: **passed**, VRAM peak coder **29.046875 GiB**, verifier **17.255859375 GiB**; token capacity **310303 / 225900**. Kết quả tại results/h200_kv11_8_smoke/. Đã dừng/dọn service. Đây là smoke, chưa phải kiểm chứng mọi workload mới; guard theo chu kỳ không phải phân vùng GPU cứng.

Hash runtime_profiles.py, start_servers.py, monitor_vram.py, colab_run.ipynb, predict.sh và A10080_SETUP.md giống trước lần thay đổi này. Snapshot: validation/colab_before_h200_tuning.json.

## Nguyên nhân của 18 câu sai ở run trước

Nguồn: analysis/h200_train100_bounded_20261103.md và logs từng câu, chỉ đọc gold offline. Run trước vẫn là **66 đúng / 18 sai / 16 abstain, PA 0.48**; không lấy mô phỏng làm điểm mới.

| Nhóm nguyên nhân | Câu sai | Quan sát trong code/log |
|---|---:|---|
| Selector đổi metric đúng thành code sai | 3 | Chọn B chỉ dựa nhận xét của 4B; không có chứng cứ số học độc lập chứng minh metric sai |
| Grounding/schema của intent | 4 | 1 tên nhân viên thay mã; 1 kỳ Tết năm trước đổi năm dương thay tra calendar; 2 shift không đúng API khiến metric báo Unknown shift rồi code fallback sai |
| Công nợ | 5 | Trừ tiền ở sai cấp tổng hợp, xử lý thanh toán/nợ lịch sử và điều kiện ngày sai; review có lúc bịa điều kiện |
| Tồn theo lô | 2 | Dùng tồn cấp sản phẩm làm proxy cho tồn từng lô; group/join sai grain, có lô bị đếm thừa |
| Giao hàng | 3 | Mặc định len(rows) là số đợt và có join làm nhân bản dòng; chưa chứng minh grain bằng schema/runtime rules |
| Ảnh hưởng tăng giá | 1 | Code tự lọc status và khoảng ngày, không dùng primitive đã kiểm; kết quả định lượng sai |

Một số code sai dùng `timestamp <= 'ngày cuối'`, làm mất phần sau 00:00 của ngày cuối; có whitelist status thiếu alias. Đây là các lỗi tổng quát, không phải khác một hằng số cần vá theo câu.

Candidate được 4B duyệt ok vẫn có 6 sai/20; candidate repaired có 12 sai/23 (chấm trực tiếp execution). Không dùng confidence của 4B làm xác suất đúng. Tăng VRAM không tự chữa lỗi này.

## Đã sửa trước mắt

1. **Grounding runtime** (datamate/grounding.py): tên/mã nhân viên, sản phẩm/alias và khách chỉ được quy về một identity duy nhất trong view hiện tại. Unknown/ambiguous bị loại intent; không bỏ filter để lấy số 0. Bao gồm splits; cache chỉ mục một lần/business, không quét toàn bảng mỗi câu. Không dựa business_id/question_id.
2. **Kiểu shift**: wire schema chỉ cho morning/afternoon; grounding nhận biểu diễn tương đương của API, từ chối shift không hỗ trợ. Không học thêm label riêng của shop.
3. **Ngày Tết**: kiểm tra period/compare_to với calendar runtime, không đổi Gregorian year. Parser time-hints hiểu trc -> truoc. Dòng rulebook lạ vẫn bị metric guard trả NotApplicable như trước; không đoán luật doanh nghiệp mới.
4. **Đối chiếu**: bỏ quyền selector tự đổi đáp án metric sang code. Nếu hai intent đã grounded tương đương và metric không đáng ngờ, giữ metric khi code mâu thuẫn. Nếu chưa đủ căn cứ, abstain. Nếu code cùng đáp án thì xác nhận bình thường.
5. **0/rỗng**: cần xác nhận code độc lập; lỗi/timeout hoặc không có kết quả không được biến thành bằng chứng xác nhận. Boolean false không bị coi là số 0. Không cấm số 0 hợp lệ đã có xác nhận.

Chưa thay việc tự chấp nhận lần repaired ở đường code; đây là rủi ro còn lại, cần kiểm chứng chính sách riêng. Không thêm một vòng review chỉ với kỳ vọng 4B sẽ đúng hơn.

## Kiểm chứng và giới hạn

- **117/117 CPU tests**, 17.784 giây: validation/generalization_tests_final.log.
- Test mới không dùng train/public gold: tên/mã giả khác nhau, duplicate names, entity không tồn tại, entity hợp lệ chưa phát sinh, product aliases, các năm calendar giả khác nhau; hoán đổi hàng/cột và rename identities qua 8 seed; schema không nhận diện không được đi fast. Test router kiểm tra xung đột và 0 cần xác nhận.
- Mock100 tích hợp P1/router hoàn tất 100 rows/logs, 91.390 giây. Mock không đo model accuracy và không được dùng làm PA mới. Bổ sung enum shift sau lượt mock được kiểm bằng suite CPU cuối.
- Smoke H200 chỉ đo service/native budgets/GPU; bản logic hiện tại **chưa chạy lại 100 mẫu model thật**.
- Không có holdout doanh nghiệp sạch để tuyên bố tổng quát hóa: bộ 100 đã phủ các doanh nghiệp train và train từng được kiểm trước đó. Chia lại train hôm nay không xóa lịch sử đã xem dữ liệu.

## Cải thiện tiếp mà không fine-tune

Ưu tiên primitive/contract thay vì thêm lời nhắc hoặc alias theo từng lỗi:

1. Ledger công nợ: một order row, aggregate payment trước join, thanh toán trước cutoff, status/payment type theo runtime; audit uniqueness và reconciliation.
2. Tồn theo lot: grain product+lot, nhập/trả/xuất theo ngày; không dùng tồn sản phẩm làm proxy cho từng lot.
3. Giao hàng: mapping grain và khóa đợt từ dữ liệu/README trước đếm; không mặc định một dòng là một đợt.
4. Code sinh phải có evidence: dùng Period.mask hoặc [start, end+1day), checked_merge/validate cardinality, totals trước/sau join. Đẩy phần này vào executor/helper có kiểm tra; prompt đơn thuần đã không đủ.
5. Chọn chính sách repaired bằng thử nghiệm độc lập, có giới hạn; không chốt ngưỡng theo 23 candidate của run này.

Đánh giá tiếp: đóng băng các sửa hiện tại, đánh giá theo nhóm doanh nghiệp/loại schema, công bố cả worst-group/coverage/sai/abstain. Tách bộ phát triển và bộ đánh giá mới trước khi xem đáp án; train hiện tại chỉ là regression. Thêm doanh nghiệp giả có sổ header+lines, flat ledger, payment một-nhiều, lot và schema ngoài từ điển để kiểm tra fallback/invariants. Không thêm lỗi của tập đánh giá vào luật rồi tiếp tục gọi nó là holdout. Không dùng public để phát triển.

## Bảo mật

Chỉ service/model/toolchain chung nằm trên H200. Prompt thật được người dùng cho phép vào RAM/GPU qua SSH; thay tên nhạy cảm ở local trước HTTP, không upload file dữ liệu/source, không lưu request payload ở remote. Kết quả và tài liệu này ở local. Alias không ngăn quản trị viên host đọc dữ liệu trong RAM. Sau smoke/run phải stop/clean; không dừng tenant khác.
