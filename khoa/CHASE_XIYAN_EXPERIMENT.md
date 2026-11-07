# Thử nghiệm CHASE/XiYan-inspired

Đây là một bản thực nghiệm lấy ý tưởng từ [CHASE-SQL](https://arxiv.org/abs/2410.01943) và [XiYan-SQL](https://arxiv.org/abs/2507.04701), không phải bản tái lập hoàn toàn: không có các generator fine-tune riêng, synthetic-example pipeline hay selector huấn luyện của hai paper. Mô hình và tài nguyên của paper không phải cấu hình 9B+4B hiện có.

Trong mode `--code_vote_strategy chase`, mỗi route dùng 9B tạo plan độc lập có cấu trúc, rồi code theo một trong ba hướng: chia bài toán và kiểm tra bước trung gian; SQL theo thứ tự scan/filter/join/aggregate; Pandas có ví dụ giả định để kiểm tra semantics. Ví dụ giả định chỉ là gợi ý, không phải dữ liệu thật hoặc oracle. Probe và catalog có sẵn được dùng để hỗ trợ grounding. Các plan là giả thuyết, không được chứng minh chỉ nhờ định dạng.

Các ứng viên thực thi được nhóm theo kết quả, tính phiếu và số route family. Nếu có ít nhất hai cụm có candidate code, 4B so sánh đại diện của hai cụm, chỉ ghi `selector_shadow`; kết quả chính vẫn theo vote và các điều kiện abstain hiện tại. Đây là 4B chưa huấn luyện làm selector, khác selector của paper. Gold chỉ đọc ở bước offline đánh giá sau inference.

Mỗi slot có tối đa ba lần sinh: một lượt đầu, tối đa hai repair. Mỗi vòng repair xử lý song song các slot lỗi; timeout sinh code cũng tính là một lần. Thời gian và budget còn lại có thể khiến không dùng hết số lần. Chương trình sửa thay thế slot cũ, không tạo thêm phiếu.

Chạy `colab_chase_100.ipynb` trước để kiểm tra dịch vụ/schema, sau đó `colab_chase_calib300.ipynb` nếu kết quả và thời gian chấp nhận được. Chọn A100 40 GB, `RESUME_RUN_NAME=''`, Run all. Không resume run source/cấu hình cũ. 300 câu là tập train 26 doanh nghiệp, không phải holdout mới; inference không đọc gold. Mỗi notebook dùng 4 worker, K=3/min=2, 360s/câu, tổng ngân sách lần lượt 7200s và 21600s. Nếu hết ngân sách toàn run, cần kiểm tra `run_status.json` và log để biết số câu thực sự chạy.

Offline `code_vote_analysis.json` có thêm `oracle_code_candidates` (ít nhất một slot khớp gold), `route_outcomes` và `selector_shadow_outcomes`. K2/min2 và min3 chỉ là replay trên cùng candidate/log; thời gian thực chạy khác có thể khác.

## Nguồn ngữ nghĩa có thể mở rộng

Không có một bộ công thức ngoài mạng nào bảo đảm bao phủ và đúng mọi shop/private test. Rulebook runtime và câu hỏi vẫn quyết định định nghĩa. Tài liệu có thể tham khảo để thiết kế cấu trúc, không tự động thay thế rulebook:

- [dbt MetricFlow](https://docs.getdbt.com/docs/build/about-metricflow) và [semantic models](https://docs.getdbt.com/docs/build/semantic-models): mô hình entity, dimension, measure, metric và liên kết; hữu ích làm khuôn cho registry có grain, đơn vị, điều kiện và provenance.
- [Schema.org Order](https://schema.org/Order): từ vựng order, product, invoice; không định nghĩa doanh thu của cuộc thi.
- [GS1 Global Data Model](https://ref.gs1.org/guidelines/gdm-implementation/): thuộc tính hàng hóa và đơn vị; không suy ra hệ số quy đổi riêng từng shop.
- [FIBO](https://spec.edmcouncil.org/fibo/index.html): từ vựng tài chính rộng, không phải rulebook nợ và bán lẻ của bài thi.

Chỉ đưa công thức mới vào thực thi sau khi định nghĩa grain, thời điểm, đơn vị, null, trạng thái, nguồn, điều kiện áp dụng và test đối kháng. Thiếu evidence thì dùng code path hoặc abstain. Không tải các nguồn này trong inference offline.
