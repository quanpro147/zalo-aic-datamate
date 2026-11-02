> Cập nhật sau khi tiếp tục (2026-11-02): pipeline local, samples100, evaluator, launcher và notebook đã được triển khai. Đọc **STATUS.md** và **README.md trong khoa/** để biết trạng thái hiện tại. Danh sách “việc còn lại” bên dưới là bàn giao lịch sử; không coi là hiện trạng. Chưa chạy model thật/GPU hoặc đóng gói Docker trọng số. Ngân sách triển khai mặc định là **1 lần đầu + tối đa 5 lượt thử thêm**, tính cả ứng viên B, theo yêu cầu gốc “5 lần retry”.

# HANDOFF — để Codex làm tiếp

Đọc trước: `../README.md` (thể lệ), `../data_raw/*/rulebook.md` (bản train và public **khác nhau**, phải đọc lúc chạy), `STATUS.md`.

## Yêu cầu gốc của người dùng (giữ nguyên)

1. Viết toàn bộ code vào `khoa/`. Người dùng sẽ upload **nguyên folder `ZAIC/` lên Colab (A100)** để chạy. Không sửa `README.md` và `data_raw/`.
2. **Qwen3.5-9B** sinh code lần đầu, **tối đa 5 lần retry**. **Qwen3.5-4B** làm verifier. Tổng 14.312.969.456 tham số, dưới trần 15B.
3. Áp dụng các phương pháp:
   - **SemEval 2025 (Samsung)**: tóm tắt bảng, mẫu giá trị của cột liên quan, số dòng, dự đoán kiểu đáp án, sinh code, vòng sửa lỗi.
   - **CHASE-SQL**: chỉ sinh **ứng viên Python/SQL thứ hai khi câu khó hoặc kiểm tra phát hiện mâu thuẫn**. Chạy cả hai rồi so điều kiện lọc, quy tắc nghiệp vụ và kết quả. Không bỏ phiếu máy móc theo giá trị số.
   - **Verifier tách riêng (Core Intelligence)**: model 4B xem câu hỏi, rulebook liên quan, code đã chạy và kết quả trung gian, rồi chỉ ra lỗi cụ thể (nhầm doanh thu với tiền khách trả, sai kỳ thời gian, đếm trùng đơn…). **Chỉ khi 4B yêu cầu sửa thì 9B mới sửa** và chạy lại.
   - **OceanBase DataPilot**: biến định nghĩa trong rulebook thành **thư viện hàm đã test** và SOP có version.
   - **Google DS-STAR**: Planner → Coder → Verifier **kiểm tra kế hoạch trước khi viết code** → Router sửa từng bước. Bước phân tích file dữ liệu là quan trọng nhất.
4. Hoàn thiện pipeline sao cho bao trùm được điểm cao nhất. Tạo **folder 100 mẫu** từ train, phủ các loại bài toán, kiểu output và doanh nghiệp. Sau đó đưa code/lệnh để người dùng test trên 100 mẫu này.

## Đã có (dùng lại, đừng viết lại)

```
khoa/
  datamate/cleaning.py   parse_number, parse_date, infer_and_convert, norm_text (đúng chuẩn chấm),
                         key_text (bỏ dấu), col_key (camelCase), person_key, status_kind, pay_kind, is_walkin
  datamate/loader.py     load_business(biz_dir) -> (tables: dict[str, DataFrame], meta)
                         meta = {readme, kinds{table:{col:date|number|time|text|empty}}, sources, notes, ...}
                         cache pickle tại $DATAMATE_CACHE (mặc định /tmp/datamate_cache); bump CACHE_VERSION khi đổi logic
  datamate/helpers.py    thư viện cho sandbox: Periods/Period (tuần, tháng, tháng này, cùng kỳ tháng trước, quý,
                         Tết theo calendar.csv, trước Tết, N ngày gần nhất, until), round_money (nửa lên),
                         round2, pct_change, pct, order_flags/valid_orders (huỷ/trả cả đơn, dòng âm, return_ids),
                         top_k/rank_desc (tie theo mã tăng dần), match_name/best_match/find_rows (khớp tên không dấu),
                         dedupe_names, coverage (kỳ ngoài dữ liệu -> unanswerable), lookup_factor, answer()/unanswerable()
                         (answer in ra dòng '__ANSWER__{json}' và chuẩn hoá kiểu)
  precache.py            python khoa/precache.py --data_dir data_raw/public_test/data [--report]
  tools/validate_revenue.py  kiểm chứng helpers + dữ liệu sạch với train answers
```

Môi trường local: Windows, Python 3.10 Anaconda, pandas 2.2, đã cài `python-calamine` và `duckdb`. Khi in tiếng Việt ra console cần `PYTHONIOENCODING=utf-8`. Local không có GPU đủ chạy 9B, nên mọi phần LLM phải test bằng backend **mock**.

## Việc còn lại (theo thứ tự ưu tiên)

1. **Sửa lỗi biz_124** (xem STATUS). Sau đó mở rộng `tools/validate_revenue.py` thành bộ kiểm chứng cho nhiều loại câu: số đơn, tỉ lệ huỷ, top-k bán chạy (số lượng quy về đơn vị cơ bản), công nợ đến hết ngày X, tồn kho, giá nhập bình quân, hiệu ứng tăng giá, Tết. Các lời giải viết tay đã khớp đáp án chính là **ví dụ code đã kiểm chứng** để đưa vào prompt (few-shot theo loại câu).
2. **`datamate/profiler.py`** (DS-STAR + SemEval). Với mỗi doanh nghiệp, cache một bản mô tả gồm: từng bảng với nguồn file/sheet, số dòng, cột, kiểu, khoảng min/max của cột ngày, giá trị phân biệt của cột phân loại (trạng thái kèm ánh xạ `status_kind`, phương thức thanh toán, nhóm hàng, kênh) và 3 dòng mẫu. Thêm `meta['notes']`, câu "Dữ liệu có đến hết dd/mm/yyyy" trích từ README, và README (cắt khoảng 6000 ký tự). Theo từng câu hỏi, thêm `find_mentions(question)`: dò tên hàng/khách/nhóm/NCC xuất hiện trong câu (bỏ dấu, khớp mờ) và trả giá trị chính xác kèm bảng.cột.
3. **`datamate/sop.py`**:
   - `classify(question)` chạy tất định bằng từ khoá. Kết quả gồm loại câu (revenue, order_count, cancel, avg_order, growth/compare, top_k, qty_sold, customer_rank, debt, inventory, import, price, price_effect, profit, pharmacy, delivery, best_day/hour/month, tet, shift, slow_mover, staff, ngành: sửa xe/điện thoại/mẹ & bé), **kiểu đáp án dự đoán** và **độ khó**. Đo độ chính xác dự đoán kiểu trên 3000 câu train.
   - SOP cho từng loại câu: công thức theo rulebook và tên helper cần gọi.
   - `parse_time_expr(question, as_of)`: chuẩn hoá `th3/2026`, `T7/2025`, `Th 1/26`, `8-2026`, `02/2025`, `Quý 2/2026`, `tuần rồi`, `hqua`, `bữa qua`, `dịp Tết 2026` thành Period cụ thể, rồi ghi vào prompt.
   - Lưu ý từ dữ liệu train:
     - list thường là top-k, nhiều số theo thứ tự câu hỏi, hoặc tồn `[nguyên, lẻ]`;
     - table là top khách nợ, cột `["khach_hang","so_tien_no"]`;
     - boolean là "tăng liên tục";
     - câu "tháng nào" trả date dạng `YYYY-MM`;
     - "nhân viên bán giỏi nhất" trả mã NV.
4. **`datamate/llm.py`**:
   - Khởi chạy 2 tiến trình `python -m vllm.entrypoints.openai.api_server`, cổng 8000 cho 9B (`served-model-name coder`) và 8001 cho 4B (`verifier`), dùng `--enable-prefix-caching --seed 0`.
   - Thêm `--limit-mm-per-prompt '{"image":0,"video":0}'` vì Qwen3.5 là model đa phương thức. Nếu server chết thì thử lại không có cờ này.
   - Chia bộ nhớ theo VRAM: GPU ≥70GB đặt `gpu-memory-utilization` 0.45/0.25, bf16. A100 40GB đặt 0.55/0.33; nếu thiếu bộ nhớ thì dùng `--quantization fp8`. Có 2 GPU thì mỗi model một GPU. `max-model-len` 32768.
   - Client gọi HTTP bằng `requests` với temperature 0 và seed cố định, truyền `chat_template_kwargs={"enable_thinking": False}` (để cấu hình được), và bỏ khối `<think>…</think>`.
   - Có backend `mock` để test local.
   - Tên model để cấu hình được: `Qwen/Qwen3.5-9B`, `Qwen/Qwen3.5-4B`.
5. **`datamate/sandbox.py`**:
   - Mỗi doanh nghiệp có một pool worker process, mỗi worker nạp pickle một lần.
   - Trên Linux, worker `fork` một tiến trình con cho mỗi lần chạy code. Cách này cô lập trạng thái (code có thể sửa DataFrame tại chỗ) và cho phép kill khi quá timeout. Trên Windows thì exec trực tiếp với bản copy.
   - Namespace gồm `tables`, `pd`, `np`, mọi hàm trong helpers, `AS_OF`, `P = Periods(AS_OF, CALENDAR)`, `CALENDAR`, `README`, và `sql(q)` (duckdb, mỗi bảng đăng ký theo tên trong ngoặc kép).
   - Trả về stdout (cắt khoảng 4000 ký tự), lỗi/traceback và đáp án lấy từ dòng `__ANSWER__`.
6. **`datamate/prompts.py` + `datamate/agent.py`**. Luồng xử lý mỗi câu:
   1. Context: rulebook đầy đủ đặt ở đầu system prompt để tận dụng prefix cache, rồi profile, mentions, mốc thời gian đã chuẩn hoá, loại câu với kiểu dự đoán và SOP, cuối cùng là 1–2 ví dụ đã kiểm chứng.
   2. Planner (9B) viết kế hoạch ngắn: bảng/cột, bộ lọc, kỳ thời gian, quy tắc rulebook áp dụng, kiểu đáp án.
   3. Plan-Verifier (4B) trả JSON `{ok, issues}`. Nếu không ok thì Planner sửa một lần (Router).
   4. Coder (9B) viết code, bắt buộc gọi `answer(...)` và in kết quả trung gian. Nếu lỗi hoặc không có đáp án thì retry kèm traceback, **tổng cộng ≤5 lần**.
   5. Verifier (4B) trả JSON `{verdict: ok|fix, issues, confidence}`. **Chỉ khi verdict là `fix`** thì Coder sửa (vẫn tính trong ngân sách 5 lần).
   6. CHASE: chỉ chạy khi câu khó, khi verifier vẫn chưa ok, hoặc khi sanity check thất bại (NaN, doanh thu bằng 0, percent vô lý, list rỗng). Lúc đó sinh ứng viên B theo hướng khác (dùng `sql()` / divide-and-conquer). Nếu A và B trùng thì chấp nhận. Nếu khác thì Selector (4B) so sánh bộ lọc, quy tắc và kết quả để chọn A, B hoặc không chọn.
   7. Abstain khi không chọn được ứng viên hoặc sau 5 lần vẫn lỗi. Lý do: kỳ vọng điểm là 2p−1, nên chỉ trả lời khi p > 0.5.
7. **`run.py`**:
   - Tham số: `--split_dir` (chứa questions.jsonl, rulebook.md, calendar.csv) và `--data_dir` (mặc định `<split_dir>/data`), `--out`, `--concurrency`, `--limit`, `--resume`.
   - Gom câu theo doanh nghiệp, chạy song song bằng thread.
   - Ghi `submission.jsonl` **ngay sau mỗi câu**, kèm log từng câu tại `logs/<id>.json` (id, đáp án, thời gian, plan, code, output, verdict).
   - Đặt time budget cho từng câu. Cấm mọi logic dựa trên id câu hỏi hoặc business_id.
8. **`evaluate.py`**: chấm PA đúng README §5:
   - string chuẩn hoá theo `norm_text` và nhận alias;
   - number khớp chính xác;
   - percent làm tròn 2 chữ số;
   - list khớp theo vị trí;
   - table khớp dòng như tập hợp, cột theo tên chuẩn hoá rồi mới theo vị trí;
   - unanswerable khớp khi đáp án là null.

   Báo cáo theo kiểu đáp án và theo loại câu.
9. **`build_samples.py` → `khoa/samples100/`**:
   - Chọn 100 câu train phân tầng theo kiểu đáp án (giữ đủ list/table/boolean/date/string/unanswerable), loại câu và doanh nghiệp, seed cố định.
   - Ghi `questions.jsonl`, `answers.jsonl`, `rulebook.md` và `calendar.csv` (copy từ train).
   - **Không copy data**: run.py nhận `--data_dir ../data_raw/train/data`.
10. **`colab_run.ipynb`** + `requirements.txt` (`vllm`, `python-calamine`, `duckdb`, `openpyxl`, `requests`). Notebook gồm các cell: mount/upload, cài đặt, precache, khởi chạy 2 server, chạy samples100, evaluate. Thêm `predict.sh` cho Docker (đọc `/data`, ghi `/result/submission.jsonl`, `/result/logs/`).

## Lệnh hữu ích

```bash
export PYTHONIOENCODING=utf-8 DATAMATE_CACHE=khoa/.cache_local
python khoa/precache.py --data_dir data_raw/train/data --report
python khoa/tools/validate_revenue.py
```
