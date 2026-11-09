# Phân tích hồi quy và hướng đi sau pilot LoRA

Ngày: 08/11/2026. Đối chiếu baseline `pilot760_g4_9b_20261107_165207_203906` với adapter `lora_eval_a10040_20261108_082420_433359` theo cùng ID. Chi tiết26câu đổi outcome lưu ở `lora_changed_outcomes_20261108.json`; mỗi câu có timeout events, lỗi intent, candidate theo family và quyết định vote của hai lượt.

## Kết luận để quyết định compute

Chưa cần chạy lại full631 bằngbase trênA10040. Có lỗi nội dung và intent cụ thể đủ để triển khai vòng cải thiện; phép đo cùngGPU chỉ là đối chứng bổ sung nếu sau này cần xác nhận mức tăng nhỏ. Không bỏ qua khác biệt batching/latency, nhưng không lấy nó làm lời giải thích chung cho hồi quy.

Trong26câu đổi outcome có13câu tốt lên và13câu xấu đi. Do đúng→sai mất2điểm, sai→đúng được2điểm, tổng vẫn tăng4điểm trên631. Các câu cùngoutcome nhưng khácđápán không thuộc26câu này.

| Nhóm chuyển đổi | Số câu | Có timeout trong lượt adapter | Không có timeout trong lượt adapter |
|---|---:|---:|---:|
|Đúng → abstain|11|3|8|
|Abstain → sai|2|0|2|
|Sai → đúng|4|3|1|
|Abstain → đúng|7|1|6|
|Sai → abstain|2|1|1|

**10/13câu hồi quy không có timeout trong log mới.** Ngược lại,4/11câu trở thành đúng vẫn cótimeout. Đây là tương quan trongtrace, không phải phép đo nhân quả: không được quy3câu vừahồiquy vừa timeout hoàn toàn choGPU, cũng không coi cáctácđộng sốhọc/batching là bằng0 khi log không timeout.

## 1. Ưu tiên sửa intent trước khi tăng epoch

4câu fastcũ đúng nayabstain đều có intentmới khônghợp lệ. Trongđó3câu khôngtimeout:

- q_60cf9bf3b9b5: câu hỏi tỷ trọng kháchsỉ, model sinh `compare_filters={"customer_group":""}`; rawintent có dictionaryrỗng vềýnghĩa nhưng khôngrỗng vềcấu trúc.
- q_790a875887b6: hỏi top3sảnphẩm, model tự thêm `compare_filters={"shift":"afternoon"}` dù câu không yêu cầu so sánh ca.
- q_7931f49fa47c: hỏi số lượng hômqua, model đưa `"hqua"` vào filterproduct.
- q_12bcf28ac9f0: câu tổng doanhthu nhânviên, model tự thêm comparefilters theo nhânviên; có probequeue timeout, nhưng lỗiintent đãxuất hiện trước khi đi code.

Trong49lỗi comparisonfilters củaadapter,5rawresponse chỉ có giátrị rỗng và44cógiátrị thật. Vì vậy chỉ làm sạchemptyfields có thể sửa một phần, không thể xóa comparefilters vôđiềukiện rồi coi hếtlỗi.

Hướng triển khai:

1. Chuẩn hóa field optional rỗng theo contract (ví dụ chuỗi rỗng/null vềabsence khi không cóngữnghĩa filter), kiểm trênfixturetrain và tấtcảintentlogcũ. Không bỏ một điều kiện cógiátrị thật.
2. Làm rõ điều kiện `compare_filters` trong schema/prompt: chỉ xuất hiện trong phépso sánh phùhợp; tổng/top-k/share thường trảobjectrỗng khi khôngcó yêu cầu so sánh khác. Promptvídụ lấy từtrain hoặc fixturetổnghợp.
3. Khi intentkhônghợplệ, thử một lượt sửaJSON ngắn với lỗi cụthể và danh sáchthựcthể; vẫn nằm trong deadlinecâu, vẫn qua validation và đồngthuận hiệncó. Đo xem lượt sửa này có rẻ hơn chuyển ngay sang3slot không. Không tựchấp nhận ruleintent vì đãbiết goldvalidation đúng.
4. Trainv2 thêm intent/normalization records đãkiểmchứng từtrain. Nếu servingadaptertheorequest hỗtrợ targetmoduleshiệntại thì thử basechointent/normalize, adapterchocode/repair; chưa mặcđịnh có tínhnăng đó và chưa cần dựng2bản9B trênA10040.

## 2. Vote đang chặn nhiều đáp án sai; chưa nới abstain

Trong11câu đúng→abstain,7câu vẫn có ít nhất1candidateđúng,4câu không cócandidateđúng cuối. Không thể cứu cả11bằng chọncandidate vì4câu thiếu hẳn lời giải đúng.

Hai câu abstain→sai khôngcótimeout:

- q_2306395cb34a: baseline cácslotra0/1/0; adapterra0/1/1. Goldunanswerable. Đồngthuận tăng nhưng đồngthuận trên đápán khôngcó bằngchứng.
- q_f0ba4122749b: baselineSQLsai9974784 nhưngPandasđúng1240050; adapterSQL/Pandascùngsai9974784 nên đượcchọn.

Đây là lỗi sai tươngquan/ngữnghĩa. Tăng sốvote, chọnSQL mọi lúc hoặc lấycandidateđầu không giảiquyếtđược. Giữ chínhsáchvote hiện tại cho thí nghiệm tiếp; không dùng gold để replay chọncandidateđúng rồi gọi đó là khả năng thực tế.

Một số hồiquy khôngtimeout cho thấy vấnđề tínhtoán rõ: hỏi sốđơn quý3 có hai slotra1794 trongkhiSQLra5204; hỏi sốly sizeL có slotra doanhthu106353000 trongkhiSQLra sốlượng2435. Dữliệu/prompt cần giữ grain, đơnvị, kỳ thời gian và metric; không chỉ học cách tránh exception.

## 3. Sửa hàng đợi probe là công việc kỹ thuật riêng

Logtoànlượt có41probe timeout trênA10040 so với9trênG4. Trong `datamate/llm.py`, RequestGate chỉ xếp normalize/intent/intent_verify vào nhómshort; probeđangvào nhómlong. Trong `agent.py`, probe chỉ códeadline20giây, có thể hếtbudget khi chờ slot sinhcode khác.

Đềxuất: xếpprobe vào nhómrequestngắn/ưu tiên, giữ reserve và tổnginflight hiện tại; ghi queue_seconds/service_seconds rõ, không tăngdeadline tấtcả request. Kiểm thử không làm starvation code. Đánhgiá giảmqueue timeout trước, sau đó mới đoPA; không hứa sửaqueue sẽ cứuđược15abstain cótimeout.

Tách patchqueue khỏi patchintent để attribution dễ hơn. Các đổi này là sửa đềxuất, chưa áp vào code trong nhiệm vụ phân tích.

## 4. Dữ liệu trainv2 phải thêm nội dung còn thiếu

462records hiện có đãhọc generation/repair nhưng khôngcó unanswerableđượcduyệt.4/6câu sai hiện tại cógoldunanswerable. Ưu tiên các cặp train đủ/thiếu dữliệu với bằngchứng:

- Thiếu cột/quan hệ kháchhàng khác với kháchhàng thật có0đơn.
- Kỳngoài coverage khác với kỳ cócoverage nhưng khônggiaodịch.
- Không cóthuộctính taynghề/địachỉ khác với chuỗirỗng là đápán.
- Côngnợ tại mốcngày: openingbalance, ledger, paymentallocation, trạngthái và cutoff.
- Tổng/đơnvị/grain: sốđơn khác sốdòng; sốly khác doanhthu; hộp/vỉ/viên.
- Làmtròn theo rulebook và outputtypepercent/number.

Review78recordpending và744negative/errorattempts của300nguồntrain trước; lấy thêmnguồntrain chưa dùng nếu thiếuđộphủ. Không chuyển26câuvalidation đượcchẩnđoán thành targettrain. Mỗi positive phải replay đúng và cókiểmchứngngữnghĩa; giữsourceweight để một câu nhiềulời giải không lấnát dữliệu.

## 5. Trình tự thực hiện đề xuất

1. CPU: bổsung fixture/traincases cho intentoptionalfield và entitygrounding; chuẩn bị packet sửaintent và audit rawintent đãcó. Chỉ normalizationngữnghĩa khôngmơhồ mới làm tựđộng.
2. Code: patch probepriority độc lập, cótestqueue vàlog; patchintentrepair riêng. Giữ modelv1 để không trộn đổiweights với đổiflow.
3. GPU: chạy tậpchẩnđoán nhỏ gồm13câu hồiquy và một nhómcontrol lấy cốđịnh từnhữngcâu trước/sau đềuđúng, phủbusiness/family/outputtype. Côngbố đây là regression-setđãchọn theo lỗi, không lấy PAtrêntập này làm ước lượng tổngquát. Không cầnfull631base ngay.
4. Dữliệu: chốt bộtrainv2 từtrainpartition, gồm code/repair tốt của v1 cùng intent vàanswerability mới. Có thể làmCPU song song vớibước3.
5. Thêmwarm-start từadapterv1; trainv2 trongrunmới vớioptimizer/scheduler mới vàkernelđãkiểm. Không dùng `--resume` checkpoint0029đãhết1epoch để giảtrainthêm.
6. Chạy fullvalidation631 khi đãcóv2/flowứngviên; so vớiv1cùngprofileA10040. Nếu chỉ đổiflow, phảighiđúng rằng đó là hiệuquảflow; nếu cảflowvàweightsđổi cần thêm đốichứngv1trênflowmới khi chọn triểnkhai.

Checkpointv1 có thể làm điểmkhởiđầu trainv2, nhưng khôngnên lặp462record thêmnhiềuepoch trước khi thêm taskintent/unanswerable. Không bắt buộcDPO/RL hoặcselector ởbước kếtiếp.
