# DataMate: chạy từ thư mục ZAIC

Code nằm trong `khoa/`, dữ liệu gốc không sửa. Inference chỉ đọc questions,
rulebook, calendar và data; không đọc answers. Mọi định nghĩa phải lấy rulebook
của split đang chạy. SOP và gợi ý kiểu đáp án chỉ hỗ trợ lập kế hoạch.

## Chạy local (không GPU)

```bash
pip install -r khoa/requirements.txt
python khoa/build_samples.py
python -m unittest discover -s khoa/tests -v
python khoa/run.py --split_dir khoa/samples100 --data_dir data_raw/train/data --out khoa/results/mock/submission.jsonl --backend mock --concurrency 2
python khoa/evaluate.py --answers khoa/samples100/answers.jsonl --questions khoa/samples100/questions.jsonl --predictions khoa/results/mock/submission.jsonl --report khoa/results/mock/report.json
```

Mock chỉ kiểm tra đường đi dữ liệu, thực thi và log; **luôn nộp abstain**,
PA=0 không phản ánh chất lượng model. Kết quả 100 mẫu là chẩn đoán, không phải
ước lượng điểm test độc lập. Các mẫu cố định theo seed, phủ 30 doanh nghiệp và 8 kiểu đáp án.

## Colab A100

Mở `colab_run.ipynb`, chỉnh đường dẫn ZAIC trên Drive rồi chạy lần lượt.
Hai server Qwen3.5-9B (`coder`, cổng 8000) và Qwen3.5-4B (`verifier`, 8001)
dùng temperature=0, seed=0, không thinking mặc định. Tổng tham số theo handoff:
14.312.969.456; thông tin giấy phép/ngày công bố/trọng số cần đối chiếu trước nộp.
Cài GPU riêng bằng `requirements-gpu.txt`. Chưa kiểm chứng tải model/VRAM trên máy local.

```bash
python khoa/precache.py --data_dir data_raw/train/data --report
python khoa/start_servers.py
python khoa/run.py --split_dir khoa/samples100 --data_dir data_raw/train/data --out khoa/results/qwen/submission.jsonl --concurrency 2 --time_budget 180
python khoa/evaluate.py --answers khoa/samples100/answers.jsonl --questions khoa/samples100/questions.jsonl --predictions khoa/results/qwen/submission.jsonl --report khoa/results/qwen/report.json
```

Nếu thiếu VRAM, tắt server cũ theo PID trong `server_logs/pids.json`, rồi thử
`--quantization fp8` hoặc `--max_model_len 16384`. Không tự đổi checkpoint.
Chỉ bật `--resume` với cùng cấu hình và dữ liệu; muốn thử model sau mock phải dùng output mới.

## Luồng xử lý

Profiler cung cấp nguồn file/sheet, số dòng, kiểu cột, khoảng ngày, mẫu giá trị,
trạng thái và mentions. 9B lập kế hoạch; 4B duyệt trước code; 9B sinh code và chỉ
sửa kết quả đã chạy khi 4B yêu cầu `fix`. Lỗi runtime/thiếu answer được sửa trực tiếp.
Ngân sách mặc định **1 lần đầu + tối đa 5 lần thử thêm**, tính chung cả ứng viên B.
Câu khó hoặc sanity check bất thường kích hoạt ứng viên độc lập; 4B chọn dựa trên
code/bộ lọc/quy tắc/kết quả trung gian. Không chọn được hoặc confidence ≤0.5 thì abstain.

Linux giữ một worker cho mỗi doanh nghiệp đang chạy và fork từng lần thực thi;
Windows spawn từng lần. Code chạy trong process riêng, không phải sandbox bảo mật
cho code đối địch. Toàn bộ inference cần chạy trong container offline, data read-only.
Log từng câu lưu ở cạnh submission, trong `logs/`; ghi submission và fsync sau mỗi câu.
`--total_budget` mặc định 19.800 giây cho toàn bộ inference; `predict.sh` trừ thời gian
khởi động model khỏi 6 giờ và chừa 120 giây kết thúc. Chưa đo throughput/tính tất định
trên GPU. Confidence hiện do verifier tự báo, chưa được hiệu chỉnh từ thực nghiệm.

## Docker

`predict.sh` là entrypoint đọc `/data`, ghi `/result`. Cần đóng gói Python/CUDA,
dependencies và hai checkpoint tại `/models` vào image trước khi chạy offline.
Chưa có image chứa trọng số được build/test; không coi script là bản Docker đã nộp được.

Cờ text-only/thinking của vLLM tham khảo recipe chính thức:
https://github.com/vllm-project/recipes/blob/main/Qwen/Qwen3.5.md
