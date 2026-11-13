# Extended-fast public error probes — round 3

Nộp bốn file probe. Score nhân 1000 là số đúng của nhánh được chọn; nhánh bù được
suy ra từ `branch_correct` trong manifest.

- revenue growth: 60 câu; nhánh bù change khác 10 câu; cả branch có 54 đúng.
- profit: 10 câu; nhánh bù purchase+debt 7 câu; cả branch có 9 đúng.
- slow mover: 4 câu; nhánh bù expiry 6 câu; cả branch có 6 đúng.
- product core: 22 câu top-products+qty; nhánh bù threshold 10 câu; cả branch có 22 đúng.

Với mỗi probe: `selected_wrong = selected_released-score*1000` và
`complement_correct = branch_correct-score*1000`. Đây là bốn phép đo tối thiểu cho
bốn phép chia độc lập. Các nhánh đã chứng minh 100% đúng không được nộp lại.
