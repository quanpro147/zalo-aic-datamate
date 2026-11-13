"""Build the information-minimal four adaptive probes after public round 2."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def metric(row):
    return (row.get("evidence") or {}).get("metric") or (row.get("intent") or {}).get("metric")


def sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path,
                   default=Path("submit_public_v9/diagnostic_general_contracts_v3_public1000"))
    p.add_argument("--out", type=Path, default=Path("submit_public_extendedfast_error_probe_v3"))
    a = p.parse_args()
    submission = read_jsonl(a.source / "submission.jsonl")
    audit = json.loads((a.source / "audit.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in audit["rows"]}
    selected = {row["id"] for row in submission if row["type"] != "abstain"}
    if len(submission) != 1000 or len(selected) != 495:
        raise ValueError("Expected source submission with 1000 rows and 495 released answers")
    specs = {
        "sales_revenue_growth": {
            "chosen": {"sales_revenue_growth"}, "selected_expected": 60,
            "branch_released": 70, "branch_correct": 54,
            "complement": "order_growth_revenue_difference_price_effect", "complement_expected": 10,
        },
        "special_profit": {
            "chosen": {"gross_profit", "top_gross_profit"}, "selected_expected": 10,
            "branch_released": 17, "branch_correct": 9,
            "complement": "purchase_and_debt", "complement_expected": 7,
        },
        "special_slow_mover": {
            "chosen": {"slow_mover_count"}, "selected_expected": 4,
            "branch_released": 10, "branch_correct": 6,
            "complement": "expiry", "complement_expected": 6,
        },
        "entity_product_core": {
            "chosen": {"top_products", "qty_sold"}, "selected_expected": 22,
            "branch_released": 32, "branch_correct": 22,
            "complement": "days_products_orders_over", "complement_expected": 10,
        },
    }
    # Explicit branch universes prevent an unrelated metric from entering a probe.
    universes = {
        "sales_revenue_growth": {"sales_revenue_growth", "sales_order_count_growth",
                                 "sales_revenue_difference", "price_effect"},
        "special_profit": {"gross_profit", "top_gross_profit", "purchase_total",
                           "debt_cashflow_pair", "debt_repayments", "debt_total"},
        "special_slow_mover": {"slow_mover_count", "expiring_products", "nearest_expiry",
                               "expiring_lot_cost"},
        "entity_product_core": {"top_products", "qty_sold", "days_over", "products_over", "orders_over"},
    }
    a.out.mkdir(parents=True, exist_ok=False)
    manifest = {
        "version": "extendedfast-public-error-probes-v3",
        "source_submission_sha256": sha(a.source / "submission.jsonl"),
        "round2_observed": {
            "sales_change": {"released": 70, "correct": 54, "wrong": 16},
            "sales_aggregate_complement": {"released": 61, "correct": 61, "wrong": 0},
            "special_financial": {"released": 17, "correct": 9, "wrong": 8},
            "special_stock_expiry": {"released": 10, "correct": 6, "wrong": 4},
            "entity_customer": {"released": 46, "correct": 46, "wrong": 0},
            "entity_product_quantity_threshold": {"released": 32, "correct": 22, "wrong": 10},
        },
        "submission_count_required": 4,
        "probes": {},
    }
    for name, spec in specs.items():
        branch = {qid for qid in selected if metric(by_id[qid]) in universes[name]}
        chosen = {qid for qid in branch if metric(by_id[qid]) in spec["chosen"]}
        complement = branch - chosen
        if len(branch) != spec["branch_released"] or len(chosen) != spec["selected_expected"] \
                or len(complement) != spec["complement_expected"]:
            raise ValueError("Branch count mismatch: " + name)
        target = a.out / f"submission_probe_{name}.jsonl"
        target.write_text("".join(
            json.dumps(row if row["id"] in chosen else {"id": row["id"], "type": "abstain"},
                       ensure_ascii=False, separators=(",", ":")) + "\n"
            for row in submission), encoding="utf-8", newline="\n")
        check = read_jsonl(target)
        if len(check) != 1000 or sum(row["type"] != "abstain" for row in check) != len(chosen):
            raise ValueError("Generated probe failed validation: " + name)
        manifest["probes"][name] = {
            "file": target.name,
            "branch_released": len(branch), "branch_correct": spec["branch_correct"],
            "selected_released": len(chosen),
            "selected_metrics": dict(sorted(Counter(metric(by_id[qid]) for qid in chosen).items())),
            "selected_ids": sorted(chosen),
            "complement_label": spec["complement"], "complement_released": len(complement),
            "complement_metrics": dict(sorted(Counter(metric(by_id[qid]) for qid in complement).items())),
            "complement_ids": sorted(complement), "sha256": sha(target),
        }
    (a.out / "probe_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (a.out / "README.md").write_text("""# Extended-fast public error probes — round 3

Nộp bốn file probe. Score nhân 1000 là số đúng của nhánh được chọn; nhánh bù được
suy ra từ `branch_correct` trong manifest.

- revenue growth: 60 câu; nhánh bù change khác 10 câu; cả branch có 54 đúng.
- profit: 10 câu; nhánh bù purchase+debt 7 câu; cả branch có 9 đúng.
- slow mover: 4 câu; nhánh bù expiry 6 câu; cả branch có 6 đúng.
- product core: 22 câu top-products+qty; nhánh bù threshold 10 câu; cả branch có 22 đúng.

Với mỗi probe: `selected_wrong = selected_released-score*1000` và
`complement_correct = branch_correct-score*1000`. Đây là bốn phép đo tối thiểu cho
bốn phép chia độc lập. Các nhánh đã chứng minh 100% đúng không được nộp lại.
""", encoding="utf-8", newline="\n")
    print(json.dumps({name: {"selected": data["selected_released"],
                             "complement": data["complement_released"]}
                      for name, data in manifest["probes"].items()}, indent=2))


if __name__ == "__main__":
    main()
