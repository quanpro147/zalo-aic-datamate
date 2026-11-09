# Trạng thái hiện hành

Cập nhật: **09/11/2026**. Đây là entry point trạng thái; lịch sử chi tiết nằm trong Git và [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md).

## Đang làm

Thu dữ liệu vòng v2 bằng adapter v1:

- 1.319 câu residual được quan sát intent.
- 1.019 câu chưa có log được chạy ba family code; mỗi slot sửa tối đa hai lần.
- 300 câu code-only cũ được tái sử dụng.
- Mỗi chunk tối đa 100 câu, ghi từng câu và resume theo run name.

Lần quan sát gần nhất từ Colab đã hoàn thành `code_001` và `intent_001` (100 code + 100 intent) rồi chuyển sang `code_002`. Các dòng `abstain` trong chunk intent là placeholder của chế độ `intent_only`, không phải nhãn train hay lỗi model.

Hướng dẫn: [COLLECT1319_GUIDE.md](COLLECT1319_GUIDE.md).

## Mốc chất lượng

| Mốc | Kết quả | Diễn giải |
|---|---:|---|
| Public base 9B-only | **0.560 PA** | Mốc public tốt nhất đã báo |
| Adapter v1 validation631 | `0.928685 PA` | 592 đúng / 6 sai / 33 abstain; validation không hoàn toàn sạch |
| Fast/direct-only public | `0.421 PA` | Precision cao nhưng coverage thấp |
| Code-path-only public | `0.139 PA` | Code path vẫn là nguồn lỗi chính |
| Mixed intent/code min2 | `0.520 PA` | Gộp phiếu giữa các path làm kém base |

Pilot G4 300 code-only mất 8.353 giây. Log cho thấy 900 slot tạo 1.437 request code vì repair; prompt trung bình khoảng 17,7k token, completion 2,39k token và queue trung bình 25,9 giây. Vì vậy collection đầy đủ có thể cần nhiều phiên GPU.

## Sau khi collection hoàn tất

1. Chạy `colab_process_collect1319.ipynb` trên CPU: kiểm hash, đối chiếu gold, replay và giữ pending/negative riêng.
2. Review manifest, unanswerable, literal output, ngày tháng, grain/join và các record không ổn định.
3. Tạo dataset v2; warm-start từ adapter v1 với optimizer/scheduler mới.
4. Eval smoke20 rồi full631; nếu cần tách tác động training khỏi thay đổi flow, chạy adapter v1 bằng cùng source mới.
5. Chỉ sau đó quyết định giữ adapter v2 và đóng băng Docker/private.

## Giới hạn đã biết

- Validation/test đã được mở và prompt lịch sử có ví dụ trùng; không dùng chúng để tuyên bố generalization sạch.
- Gold-match và replay trên một database chưa chứng minh chương trình đúng ngữ nghĩa.
- Unanswerable chưa đủ dữ liệu được giữ pending, không tự đưa vào SFT.
- 4B chưa được dùng trong collection hiện tại. Các tài liệu verifier 4B/H200 là lịch sử.
- Docker 2×5090 sáu giờ chưa được test end-to-end với source hiện tại.

## Vệ sinh repository

Cache, log GPU, model, bundle upload, ZIP và corpus SFT lớn bị Git ignore. Hash/count của dataset local ở [training/ARTIFACTS.md](../training/ARTIFACTS.md). Không xóa `khoa/results/pilot760_g4_9b_20261107_165207_203906` trên Drive trước khi postprocess xong vì nó có negative attempts của 300 câu cũ.
