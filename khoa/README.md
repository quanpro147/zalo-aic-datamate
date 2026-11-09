# DataMate agent

Trạng thái ngày 09/11/2026: flow phát triển hiện tại tập trung vào 9B, extended fast contracts, ba family code và fine-tune bằng candidate đã chạy/replay. Đọc [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md) để phân biệt tài liệu hiện hành với lịch sử.

## Mốc thực nghiệm

- Public1000 tốt nhất người dùng báo: PA **0.560** với base 9B-only.
- Adapter v1 trên validation631: 592 đúng, 6 sai, 33 abstain, PA `0.928685`; validation đã được xem nhiều lần nên chỉ dùng làm regression, không gọi là holdout sạch.
- Pilot G4: 300 câu code-only hoàn thành trong 8.353 giây; 462/473 record provisional replay đúng và được dùng cho adapter v1.
- Fast/direct-only public: `0.421`; code-path-only: `0.139`. Nới vote và fallback SQL đều kém base, nên không dùng số phiếu như xác suất đúng.

Chi tiết và giới hạn: [kế hoạch research/fine-tune](PLAN_RESEARCH_TO_FINETUNE_20261107.md) và [phân tích adapter v1](analysis/lora_eval_a10040_20261108_082420_433359.md).

## Flow hiện hành

```text
raw CSV/XLSX/SQLite
  -> loader + semantic/operational views + deterministic contracts
  -> extended fast path khi đủ bằng chứng
  -> residual: rule intent + 9B intent
  -> 3 code families (decomposition, SQL plan, pandas/schema)
  -> sandbox + tối đa 2 repair mỗi slot
  -> conservative vote/abstain
```

Vòng dữ liệu v2 đang thu:

- Intent observation cho 1.319 câu residual.
- Ba nhánh code cho 1.019 câu mới; tái sử dụng log 300 câu cũ.
- Gold chỉ được đọc sau inference để phân loại; candidate phải replay, còn unanswerable/literal/mơ hồ giữ riêng để review.

Chạy theo [COLLECT1319_GUIDE.md](COLLECT1319_GUIDE.md), sau đó warm-start/eval theo [LORA_V2_A100_GUIDE.md](LORA_V2_A100_GUIDE.md).

## Kiểm thử

Từ root repo:

```bash
python -m pytest khoa/tests -q
```

Các test tích hợp artifact lớn chỉ chạy khi corpus/package local tương ứng còn tồn tại. Code, split và manifest nhỏ được commit; model weights, log GPU, cache, bundle upload, ZIP và corpus SFT lớn không commit.

## Artifact local

- `khoa/results/`: log GPU thật, được Git ignore; giữ trên Drive trước khi xóa.
- `khoa/drive_upload_*`: gói Colab sinh tự động, được Git ignore.
- `training/pilot_*`: corpus SFT sinh ra, được Git ignore; hash và trạng thái ở [training/ARTIFACTS.md](../training/ARTIFACTS.md).
- `data_raw/`: dữ liệu cuộc thi local, không commit.
- Bundle SSH được tạo lại bằng `khoa/tools/build_ssh_collect_bundle.py` và `khoa/tools/finalize_ssh_collect_bundle.py`.

## Docker/private

Docker offline 2×RTX5090 và giới hạn sáu giờ chưa được kiểm chứng end-to-end với source hiện tại. Trước private cần đóng băng model revision, source hashes, dependency lock, prompt/helper contracts và chạy lặp cùng cấu hình để đo tính tái lập.
