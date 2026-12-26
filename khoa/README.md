# DataMate agent

Trạng thái ngày 14/11/2026: public tốt nhất **0.636** (9B c0021 + 4B verifier @0.95); Docker Test Solution đã nộp; vòng 4 đang thu dữ liệu trên 1.264 câu provided-train chưa có SFT. Đọc [HANDOFF_ROUND4_20261114.md](HANDOFF_ROUND4_20261114.md) trước, sau đó dùng [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md). Các mục bên dưới là lịch sử tới 10/11.

## Mốc thực nghiệm

- Public1000 tốt nhất người dùng báo: PA **0.560** với base 9B-only.
- Extended-fast diagnostic tốt nhất: v4 PA **0.483**; không so trực tiếp với full agent 0.560.
- Adapter v1 trên validation631: 592 đúng, 6 sai, 33 abstain, PA `0.928685`; validation đã được xem nhiều lần nên chỉ dùng làm regression, không gọi là holdout sạch.
- LoRA v2 checkpoint100 trên validation631: 605 đúng, 10 sai, 16 abstain, PA `0.942948`. Run đã train tiếp đủ checkpoint250 nhưng checkpoint250 chưa được eval cùng pipeline tại thời điểm bàn giao.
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

Vòng dữ liệu hiện tại:

- Dataset train gốc đã tạo 3.989 records và hoàn tất 250 optimizer steps.
- 405 test residual đã collect đủ code+intent; postprocess giữ 1.218 records mới.
- Continuation dataset có 1.618 records = 1.218 mới + 400 rehearsal, 725 source questions, SHA `12751fa4...17623`.
- Test554 từ đây là training source; chỉ validation631 được dùng làm regression và private là đánh giá cuối chưa mở.

Continuation train/eval theo [tài liệu bàn giao 10/11](HANDOFF_CONTINUATION_20261110.md).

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

Image đã nộp Test Solution 14/11 (c0021 + 4B@0.95). Source: `khoa/docker/`, bundle `khoa/tools/build_docker_bundle.py`, build `khoa/colab_build_docker.ipynb`. Hiện 9B chỉ chạy trên GPU 0; cải tiến 2 GPU + thêm phiếu xem HANDOFF_ROUND4 §5.3.
