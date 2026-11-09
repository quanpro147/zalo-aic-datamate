# DataMate — Zalo AI Challenge 2026

> Tóm tắt toàn bộ thể lệ cuộc thi: xây dựng AI agent trả lời câu hỏi tiếng Việt trên dữ liệu bảng (CSV, Excel, SQLite).

## Trạng thái phát triển hiện tại — 09/11/2026

Pipeline hiện hành dùng Qwen3.5-9B, extended fast contracts và ba family code có execution feedback. Mốc public tốt nhất đã báo là PA **0.560**. Adapter v1 đã được eval trên 631 câu validation; vòng tiếp theo đang thu intent cho 1.319 câu residual và ba candidate code cho 1.019 câu chưa chạy để xây dữ liệu warm-start v2.

Đọc [chỉ mục tài liệu](khoa/DOCUMENTATION_INDEX.md), [trạng thái hiện hành](khoa/STATUS.md) và [hướng dẫn collect 1.319](khoa/COLLECT1319_GUIDE.md) trước. Các tài liệu H200, verifier 4B và flow v8–v10 được giữ làm lịch sử, không phải lệnh chạy mới nhất.

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Đầu vào và đầu ra](#2-đầu-vào-và-đầu-ra)
3. [Dữ liệu](#3-dữ-liệu)
4. [Rulebook — quy tắc diễn giải mặc định](#4-rulebook--quy-tắc-diễn-giải-mặc-định)
5. [Cách chấm điểm](#5-cách-chấm-điểm)
6. [Định dạng nộp bài](#6-định-dạng-nộp-bài)
7. [Yêu cầu kỹ thuật (Rule)](#7-yêu-cầu-kỹ-thuật-rule)
8. [Lịch trình và các vòng thi](#8-lịch-trình-và-các-vòng-thi)
9. [Gói Docker](#9-gói-docker)
10. [Hệ quả chiến lược](#10-hệ-quả-chiến-lược)
11. [Checklist trước khi nộp](#11-checklist-trước-khi-nộp)

---

## 1. Tổng quan

Bảng tính và cơ sở dữ liệu đơn giản là hệ thống dữ liệu phổ biến nhất: chủ tiệm ghi bán hàng và tồn kho trong Excel, giáo viên ghi điểm, phòng khám ghi lượt khám và lô thuốc, nhân sự ghi bảng công... Ai cũng có dữ liệu, nhưng gần như không ai viết được câu truy vấn. Họ chỉ muốn hỏi bằng tiếng Việt thông thường, ví dụ:

- "Tháng này bán chạy nhất mặt hàng gì?"
- "Tuần rồi bán được bao nhiêu ly trà sữa?"
- "Còn ai nợ tiền chưa trả?"
- "Thuốc nào sắp hết hạn trong kho?"

**Nhiệm vụ:** xây dựng một **AI agent** nhận dữ liệu thô + một câu hỏi tiếng Việt, rồi:

- trả về **câu trả lời đúng**, hoặc
- **từ chối trả lời** khi dữ liệu không đủ để trả lời.

Dữ liệu xoay quanh **doanh nghiệp nhỏ Việt Nam** (dữ liệu "bẩn", đa dạng nhất), nhưng năng lực cần xây dựng là tổng quát: **hỏi đáp ngôn ngữ tự nhiên trên dữ liệu bảng**.

---

## 2. Đầu vào và đầu ra

### Đầu vào (cho mỗi câu hỏi)

| Thành phần | Mô tả |
|---|---|
| **Data package** | Dữ liệu của một doanh nghiệp: một hoặc nhiều file `.csv`, `.xlsx`, `.sqlite` + file `README.md` mô tả doanh nghiệp |
| **Question** | Câu hỏi tiếng Việt đời thường (có thể viết tắt, không dấu, sai chính tả) |
| **As-of date** | Ngày "hôm nay" dùng để quy đổi các mốc thời gian tương đối: "tháng này", "tuần rồi", "cùng kỳ năm ngoái" |
| **Rulebook + Calendar** | Bộ quy tắc mặc định và lịch âm–dương, dùng chung cho mọi doanh nghiệp trong cùng một split |

### Đầu ra

Một câu trả lời cuối cùng thuộc một trong các kiểu: `number`, `percent`, `string`, `date`, `boolean`, `list`, `table`, `unanswerable` (dữ liệu không đủ), hoặc `abstain` (agent chọn không trả lời).

### Ví dụ

Input — một dòng của `questions.jsonl`:

```json
{"id": "q_06de33fa21cc", "business_id": "biz_118", "question": "sp bán dc nhiều nhất tuần rồi là gì", "as_of_date": "2026-03-04"}
```

Output — một dòng của `submission.jsonl`:

```json
{"id": "q_06de33fa21cc", "type": "string", "answer": "Xi măng Hà Tiên PCB40 bao 50kg"}
```

---

## 3. Dữ liệu

### Loại hình doanh nghiệp

Tạp hóa, quán cà phê / trà sữa, nhà hàng, nhà thuốc, cửa hàng vật liệu xây dựng, tiệm sửa xe máy, cửa hàng mẹ & bé, v.v.

- Mỗi doanh nghiệp có **12–30 tháng** hoạt động, có tính mùa vụ (Tết, Trung thu, ngày lễ, ngày lương, cuối tuần).
- Quy mô từ **vài trăm đến khoảng 300.000 dòng**.
- ⚠️ **Private test có loại hình doanh nghiệp không xuất hiện** trong training và public test → giải pháp phải tổng quát, không được "học thuộc" schema.

### Cấu trúc gói dữ liệu

```
<split>/
├── data/<business_id>/
│   ├── *.csv | *.xlsx | *.sqlite   # một hoặc nhiều file dữ liệu
│   └── README.md                    # mô tả doanh nghiệp và ghi chú
├── rulebook.md                      # quy tắc mặc định và từ vựng
├── calendar.csv                     # lịch âm–dương (Tết)
├── questions.jsonl                  # mỗi dòng một câu hỏi
└── answers.jsonl                    # chỉ có ở tập training
```

- Chất lượng `README.md` **không đồng đều**: có doanh nghiệp có data dictionary đầy đủ, có nơi vài ghi chú sơ sài, có nơi gần như trống.
- `answers.jsonl` (chỉ ở training) chứa đáp án tham chiếu, liên kết theo `id`, cùng định dạng với file nộp, thêm trường `alias` liệt kê các dạng tên khác được chấp nhận (cách viết khác có trong dữ liệu và mã hàng). Câu không trả lời được có `"answer": null`. **File nộp không cần trường `alias`.**

Ví dụ một dòng `questions.jsonl`:

```json
{"id": "q_01234", "business_id": "biz_017", "question": "thang nay hang nao ban cham nhat, ton nhieu ma ban ko dc", "as_of_date": "2026-08-27"}
```

Ví dụ một dòng `answers.jsonl`:

```json
{"id": "q_06de33fa21cc", "type": "string", "answer": "Xi măng Hà Tiên PCB40 bao 50kg", "alias": ["SP0001"]}
```

### Các split

| Split | Số doanh nghiệp | Số câu hỏi | Đáp án |
|---|---|---|---|
| Training | 30 | ~3.000 | Có |
| Public test | 10–20 | ~1.000 | Ẩn; chấm trên public leaderboard |
| Private test | 10–20 | ~500 | Ẩn; phát hành ở vòng private; **có loại hình doanh nghiệp mới** |

---

## 4. Rulebook — quy tắc diễn giải mặc định

Mỗi split có **rulebook riêng** (`rulebook.md`), quy định nghĩa mặc định của các thuật ngữ khi câu hỏi không nói rõ. **Rulebook có thể khác nhau giữa các split** → agent phải **đọc và áp dụng rulebook của chính split đang trả lời**, không được dùng bản copy của training.

Các quy tắc điển hình:

| Thuật ngữ | Nghĩa mặc định |
|---|---|
| **Doanh thu** | Tổng tiền dòng sau chiết khấu cấp dòng (voucher cấp đơn **không** trừ); **không** tính VAT và phí giao hàng; **loại** đơn bị hủy và đơn có bất kỳ món nào bị trả lại |
| **"Bán chạy"** | Tính theo **số lượng** |
| **Tuần** | Thứ Hai → Chủ Nhật |
| **"Tháng này"** | Tháng chứa as-of date, tính **đến hết** ngày as-of |
| **Giá vốn mặc định** | Giá nhập bình quân gia quyền theo lô |
| **Cửa sổ Tết** | 23 tháng Chạp → mùng 10 (âm lịch, tra `calendar.csv`) |

---

## 5. Cách chấm điểm

### Chấm từng câu

Mỗi câu được chấm **đúng**, **sai**, hoặc **abstain**.

- Câu có kiểu `abstain` hoặc **bị thiếu** → abstain.
- Mọi câu khác chỉ **đúng** khi **kiểu trùng với kiểu đáp án** **và** giá trị khớp theo quy tắc dưới đây. Không có điểm từng phần.

| Kiểu | Nội dung | Ví dụ | Quy tắc khớp |
|---|---|---|---|
| `number` | Số (VND, số đếm, số lượng) | `48250000` | Khớp chính xác. Đáp án là số nguyên hoặc làm tròn 2 chữ số thập phân |
| `percent` | Phần trăm (đơn vị %) | `-12.45` | Khớp chính xác sau khi làm tròn 2 chữ số thập phân; **dấu phải đúng** |
| `string` | Tên (sản phẩm, khách hàng, chi nhánh, thứ trong tuần...) | `"Sting dâu 330ml"` | Chuẩn hóa rồi so sánh bằng nhau (xem bên dưới) |
| `date` | Ngày ISO | `"2026-08-15"`, `"2025-09"` | Khớp chính xác `yyyy-mm-dd`; câu hỏi về tháng dùng `yyyy-mm` |
| `boolean` | `true` / `false` | `true` | Khớp chính xác |
| `list` | Danh sách tên/số **có thứ tự** | `["Cà phê sữa", "Bạc xỉu", "Trà đào"]` | Khớp theo vị trí; thứ tự theo câu hỏi hoặc rulebook; từng phần tử khớp theo quy tắc string/number |
| `table` | Bảng nhỏ: tên cột + các dòng | `{"columns": [...], "rows": [[...], ...]}` | Cột khớp theo tên chuẩn hóa, nếu không khớp thì theo vị trí. **Dòng khớp như tập hợp** (không cần thứ tự); ô tên theo quy tắc string, ô số theo quy tắc number |
| `unanswerable` | Dữ liệu không đủ để trả lời | — | Đúng **khi và chỉ khi** đáp án là unanswerable |
| `abstain` | Agent chọn không trả lời | — | Luôn tính là abstain |

**Chuẩn hóa chuỗi (string):**

1. Unicode NFC
2. Chuyển chữ thường
3. Mọi ký tự không phải chữ cái, chữ số hoặc khoảng trắng → thay bằng dấu cách
4. Bỏ khoảng trắng đầu/cuối, gộp nhiều khoảng trắng thành một

**Không bỏ dấu tiếng Việt.** Mỗi đáp án có danh sách dạng được chấp nhận: mọi cách viết tên xuất hiện trong dữ liệu của doanh nghiệp đó + **mã hàng** (ví dụ `sting dâu 330ml`, `sp0042`).

### Câu hỏi xếp hạng

- Dùng tiêu chí nêu trong câu hỏi, hoặc mặc định của rulebook nếu câu hỏi không nêu.
- Sắp xếp **giảm dần** theo tiêu chí, chỉ xét các đơn hợp lệ.
- Phần tử bằng nhau → sắp theo **mã, tăng dần**.
- Câu hỏi có hòa ở ranh giới top-k (hoặc ở hạng 1 với câu "... nhất") **bị loại khỏi tập test**.
- Nếu có ít hơn k ứng viên → đáp án là tất cả các ứng viên.

### Điểm tổng: Penalized Accuracy (PA)

$$
PA = \frac{1}{N}\sum_{i=1}^{N} s_i,\qquad
s_i = \begin{cases} +1 & \text{đúng} \\ 0 & \text{abstain} \\ -1 & \text{sai} \end{cases}
$$

- **Trả lời một câu unanswerable (bằng giá trị cụ thể) → tính là SAI.**
- Mọi câu có trọng số bằng nhau.
- Hòa điểm: ưu tiên **tổng thời gian inference ngắn hơn** trong lần chạy lại của BTC, sau đó đến **nộp sớm hơn**.

---

## 6. Định dạng nộp bài

File `submission.jsonl`, mỗi dòng một object JSON:

```json
{"id": "q_01234", "type": "string",  "answer": "Sting dâu 330ml"}
{"id": "q_01235", "type": "number",  "answer": 48250000}
{"id": "q_01236", "type": "percent", "answer": -12.45}
{"id": "q_01237", "type": "date",    "answer": "2026-08-15"}
{"id": "q_01238", "type": "boolean", "answer": true}
{"id": "q_01239", "type": "list",    "answer": ["Cà phê sữa", "Bạc xỉu", "Trà đào"]}
{"id": "q_01240", "type": "table",   "answer": {"columns": ["khach_hang", "so_tien_no"], "rows": [["Chị Lan", 3200000], ["Anh Tú", 1500000]]}}
{"id": "q_01241", "type": "unanswerable", "reason": "Dữ liệu không có giá vốn nên không tính được lợi nhuận"}
{"id": "q_01242", "type": "abstain"}
```

- Câu bị thiếu trong file → tính abstain.
- Trường `reason` là tùy chọn.
- Số lần nộp mỗi ngày theo quy định chung.

---

## 7. Yêu cầu kỹ thuật (Rule)

| # | Yêu cầu | Chi tiết |
|---|---|---|
| 1 | **Đội & điều kiện** | Theo quy định chung của Zalo AI Challenge 2026 |
| 2 | **Mô hình** | Bất kỳ mô hình có trọng số **công bố trước 01/10/2026** với giấy phép cho phép sử dụng; được fine-tune tự do. **Tổng tham số của TẤT CẢ mô hình dùng khi inference ≤ 15B** (LLM, embedding, reranker, classifier — dù có load cùng lúc hay không; MoE tính **toàn bộ** tham số). Quantize thoải mái. Phải khai báo mô hình trong README |
| 3 | **Không dịch vụ ngoài** | Chạy hoàn toàn offline trong Docker: không gọi API LLM thương mại, không tải xuống, **không mạng** (container chạy với networking bị tắt) |
| 4 | **Không có người can thiệp** | Đáp án do hệ thống tự sinh. **Cấm hard-code đáp án** hoặc logic dựa trên ID câu hỏi / ID doanh nghiệp |
| 5 | **Thực thi code** | Agent được sinh và chạy code trong container (khuyến khích, không bắt buộc). Thư mục data **chỉ đọc** → ghi file tạm chỗ khác |
| 6 | **Dữ liệu** | Được dùng dữ liệu training, dữ liệu tự tổng hợp, dataset/mô hình công khai. **Không** dùng dữ liệu public/private test để huấn luyện, **không** thu thập đáp án test bằng bất kỳ cách nào |
| 7 | **Phần cứng tham chiếu** | **2 × NVIDIA RTX 5090** (32 GB VRAM mỗi card, tổng 64 GB), **512 GB RAM**. Phải xử lý xong toàn bộ private test trong **6 giờ** (tính cả thời gian load model). Blackwell cần CUDA ≥ 12.8 và PyTorch/vLLM tương ứng; base image theo Docker guideline của BTC |
| 8 | **Điểm cuối & tái lập** | Điểm cuối cùng = điểm **lần chạy lại** Docker của BTC trên private test. File nộp ở vòng private chỉ quyết định leaderboard tạm thời và đội nào được chạy lại. Giải pháp phải đủ **tất định**: hợp lệ nếu `|PA(nộp) − PA(chạy lại)| ≤ 0.03`. Vượt 0.03 → BTC xem log, có thể chạy lại, có thể hỏi thêm; không giải thích được → **loại**. Nếu chạy lại quá giờ hoặc dừng sớm → chỉ chấm các đáp án **đã ghi** vào `/result/submission.jsonl`, phần còn lại tính abstain |

---

## 8. Lịch trình và các vòng thi

Múi giờ: **GMT+7**.

| Thời gian | Sự kiện |
|---|---|
| **26/10 – 16/11** | **Vòng 1 — Public test.** Tự chạy giải pháp trên public test, nộp `submission.jsonl` qua mục Submission. Tối đa **5 lần/ngày** (reset cuối ngày). Điểm hiện trên public leaderboard, chỉ mang tính tham khảo |
| **16/11, hạn 23:59** | **Nộp giải pháp hoàn chỉnh** (code train, code inference, dữ liệu) dưới dạng **Docker** qua form "Solution Submission". Gửi kèm **checksum** và **link Google Drive công khai**. Tối đa **2 lần nộp**, BTC chỉ đánh giá **lần cuối** |
| **20/11, 9:00** | BTC phát hành **private test** |
| **20/11 – 23/11, hạn 23:59** | **Vòng 2 — Private test.** Chạy giải pháp **đã đóng băng** trên private test, nộp `submission.jsonl`. Private leaderboard hiển thị theo thứ tự thời gian nộp |
| Sau vòng 2 | BTC chạy lại Docker, kiểm tra kết quả, review mã nguồn, phát hiện gian lận |
| **02/12** | Công bố **top 2** |

---

## 9. Gói Docker

Image phải chứa:

- Mã nguồn (training + inference)
- Trọng số mô hình
- `predict.sh`: đọc test set từ **`/data`**, ghi **`/result/submission.jsonl`**
- `README` (khai báo các mô hình đã dùng)
- **Log từng câu** tại **`/result/logs/`** (định dạng tùy ý), tối thiểu gồm: **id câu hỏi, đáp án cuối, thời gian xử lý**, cộng thêm thông tin cho thấy cách ra đáp án (code sinh ra, output thực thi...). BTC dùng log để giải quyết chênh lệch giữa kết quả nộp và lần chạy lại.

Luồng chấm: BTC mount test set vào `/data` (read-only) → chạy `predict.sh` (không mạng) → thu `/result/submission.jsonl`.

---

## 10. Hệ quả chiến lược

**1. Khi nào nên trả lời và khi nào nên abstain?**
Với xác suất đúng `p`, kỳ vọng điểm khi trả lời là `p·(+1) + (1−p)·(−1) = 2p − 1`. Abstain cho 0 điểm.
→ **Chỉ trả lời khi `p > 0.5`.** Cần một cơ chế ước lượng độ tự tin (ví dụ: chạy nhiều hướng giải và kiểm tra đồng thuận, tự kiểm tra kết quả, phân loại độ khó).

**2. `unanswerable` khác `abstain`.**
`unanswerable` là một đáp án thật (+1 nếu đúng, −1 nếu sai). `abstain` luôn là 0. Nhận diện tốt câu không trả lời được (thiếu cột giá vốn, thiếu khoảng thời gian...) là nguồn điểm quan trọng.

**3. Kiểu dữ liệu phải đúng.**
Giá trị đúng nhưng sai kiểu (ví dụ trả `number` khi đáp án là `percent`, trả ngày `2025-09-01` khi câu hỏi về tháng `2025-09`) → sai, bị −1.

**4. Thời gian tương đối & lịch âm.**
Quy đổi "tuần rồi", "tháng này", "cùng kỳ năm ngoái", "dịp Tết" theo `as_of_date`, rulebook và `calendar.csv`.

**5. Tổng quát hóa.**
Private test có loại hình doanh nghiệp mới và rulebook có thể khác → agent cần đọc schema, README và rulebook lúc chạy, không phụ thuộc schema cố định.

**6. Dữ liệu bẩn.**
Tên sản phẩm viết nhiều kiểu, câu hỏi không dấu/viết tắt, README thiếu → cần xử lý chuẩn hóa và tận dụng mã hàng (mã hàng là dạng được chấp nhận).

**7. Ràng buộc tài nguyên.**
≤ 15B tham số tổng cho mọi mô hình; ~500 câu trong 6 giờ trên 2×RTX 5090 → ngân sách khoảng **40 giây/câu** (đã trừ thời gian load model, nên thực tế ít hơn).

**8. Tất định & an toàn khi quá giờ.**
Dùng temperature 0 / greedy, cố định seed, giới hạn thời gian từng câu, và **ghi đáp án vào `submission.jsonl` ngay sau mỗi câu** để nếu bị dừng giữa chừng vẫn giữ được điểm.

---

## 11. Checklist trước khi nộp

- [ ] Mỗi dòng có `id` và `type` hợp lệ; `answer` đúng định dạng của kiểu
- [ ] Không thiếu câu nào (câu thiếu = abstain)
- [ ] Đọc `rulebook.md` và `calendar.csv` từ `/data` lúc chạy, không dùng bản hard-code
- [ ] Không có logic dựa trên `id` câu hỏi hoặc `business_id`
- [ ] Tổng tham số mọi mô hình ≤ 15B; trọng số công bố trước 01/10/2026; khai báo trong README
- [ ] Chạy được với networking tắt; `/data` read-only
- [ ] Chạy xong private test trong 6 giờ trên 2×RTX 5090 (tính cả load model)
- [ ] Kết quả tất định (`|ΔPA| ≤ 0.03`)
- [ ] Ghi log từng câu vào `/result/logs/` (id, đáp án, thời gian, code sinh ra, output)
- [ ] Ghi `submission.jsonl` tăng dần trong lúc chạy
- [ ] Docker nộp trước **23:59 ngày 16/11** kèm checksum + link Google Drive công khai
#   Z A I C  
 
