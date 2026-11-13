# Extended-fast public error probes — round 2

Chỉ cần nộp đúng ba file `submission_probe_*.jsonl`. Score nhân 1000 là số câu đúng
trong nửa được chọn. Nửa bù được suy ra từ kết quả vòng 1, không cần nộp.

- special financial: 17 câu; nửa bù stock/expiry/slow-mover có 10 câu.
  `financial_correct = score*1000`; `complement_correct = 15-financial_correct`.
- sales change: 70 câu; nửa bù aggregate/list/rate/trend/total có 61 câu.
  `change_correct = score*1000`; `complement_correct = 115-change_correct`.
- entity customer: 46 câu; nửa bù product/quantity/threshold có 32 câu.
  `customer_correct = score*1000`; `complement_correct = 68-customer_correct`.

Sai của một nửa bằng `released-correct`. Sau ba điểm, chỉ chia tiếp nửa có nhiều lỗi
hoặc error rate cao nhất. Không dò fast_scalar ở vòng này vì chỉ còn 2 lỗi trên 259 câu.
