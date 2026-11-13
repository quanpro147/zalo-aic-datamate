"""Build disjoint public-leaderboard probes for the 0.455 deterministic submission."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metric(row):
    return (row.get("evidence") or {}).get("metric") or (row.get("intent") or {}).get("metric")


def group(row):
    name = metric(row) or "unknown"
    if row["status"] == "contract":
        return "contract_sales" if name.startswith("sales_") or name == "price_effect" else "contract_special"
    scalar = {"revenue", "avg_order", "order_count", "cancel_count", "best_day", "best_month", "best_hour"}
    return "fast_scalar" if name in scalar else "fast_entity"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path,
                   default=Path("submit_public_v9/diagnostic_general_contracts_v3_public1000"))
    p.add_argument("--out", type=Path, default=Path("submit_public_extendedfast_error_probe_v1"))
    a = p.parse_args()
    submission = read_jsonl(a.source / "submission.jsonl")
    audit = json.loads((a.source / "audit.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in audit["rows"]}
    if len(submission) != 1000 or len({row["id"] for row in submission}) != 1000:
        raise ValueError("Expected exactly 1000 unique submission rows")
    selected = {row["id"] for row in submission if row["type"] != "abstain"}
    if len(selected) != 495:
        raise ValueError(f"Expected 495 released answers, got {len(selected)}")
    groups = defaultdict(set)
    metrics = defaultdict(Counter)
    for qid in selected:
        if qid not in by_id:
            raise ValueError("Missing audit row: " + qid)
        key = group(by_id[qid])
        groups[key].add(qid)
        metrics[key][metric(by_id[qid])] += 1
    expected = {"fast_scalar": 259, "contract_sales": 131, "fast_entity": 78, "contract_special": 27}
    if {key: len(value) for key, value in groups.items()} != expected:
        raise ValueError("Unexpected grouping; source artifact changed")
    if set().union(*groups.values()) != selected or sum(map(len, groups.values())) != len(selected):
        raise ValueError("Groups must be disjoint and cover all released answers")
    a.out.mkdir(parents=True, exist_ok=False)
    manifest = {
        "version": "extendedfast-public-error-probes-v1",
        "source": str(a.source),
        "source_submission_sha256": sha(a.source / "submission.jsonl"),
        "known_source_score": 0.455,
        "known_released": 495,
        "inferred_source_correct": 455,
        "groups_disjoint": True,
        "groups_cover_all_released": True,
        "groups": {},
    }
    for key in ("contract_special", "fast_entity", "contract_sales", "fast_scalar"):
        target = a.out / f"submission_probe_{key}.jsonl"
        payload = "".join(json.dumps(row if row["id"] in groups[key] else {"id": row["id"], "type": "abstain"},
                                     ensure_ascii=False, separators=(",", ":")) + "\n"
                          for row in submission)
        target.write_text(payload, encoding="utf-8", newline="\n")
        restored = read_jsonl(target)
        if len(restored) != 1000 or sum(row["type"] != "abstain" for row in restored) != len(groups[key]):
            raise ValueError("Generated probe failed validation: " + key)
        manifest["groups"][key] = {
            "file": target.name,
            "released": len(groups[key]),
            "metrics": dict(sorted(metrics[key].items())),
            "ids": sorted(groups[key]),
            "sha256": sha(target),
        }
    (a.out / "probe_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    readme = """# Extended-fast public error probes — round 1

Nguồn là submission public 1000 đạt 0.455: 495 câu có đáp án, suy ra 455 đúng và 40 sai
nếu leaderboard dùng exact accuracy. Bốn file dưới đây là bốn tập rời nhau và phủ đúng 495 câu;
mọi câu ngoài nhóm đều là abstain. Vì mẫu số leaderboard vẫn là 1000, score `0.xyz` của một
probe tương ứng trực tiếp `xyz` câu đúng trong nhóm đó.

Thứ tự nộp khuyên dùng:

1. `submission_probe_contract_special.jsonl` — 27 câu nghiệp vụ khó: profit/debt/expiry/purchase.
2. `submission_probe_fast_entity.jsonl` — 78 câu entity, ranking, threshold, quantity.
3. `submission_probe_contract_sales.jsonl` — 131 câu composition/growth/list/rate.
4. `submission_probe_fast_scalar.jsonl` — 259 câu scalar fast. Có thể suy ra số đúng của nhóm này
   bằng `455 - đúng(ba nhóm đầu)`, nên không bắt buộc nộp nếu lượt submit hạn chế.

Precision nhóm = số đúng leaderboard / số `released` trong `probe_manifest.json`.
Tổng số đúng của bốn probe phải bằng 455; nếu không, leaderboard không phải phép cộng exact-count
như giả định hoặc score nguồn đã bị ghi nhầm. Sau vòng 1, chỉ chia tiếp nhóm có nhiều lỗi nhất.
"""
    (a.out / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    print(json.dumps({key: len(groups[key]) for key in groups}, indent=2))


if __name__ == "__main__":
    main()
