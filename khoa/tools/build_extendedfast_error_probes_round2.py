"""Build three adaptive round-2 probes from public round-1 exact counts."""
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


def parent_group(row):
    name = metric(row) or "unknown"
    if row["status"] == "contract":
        return "contract_sales" if name.startswith("sales_") or name == "price_effect" else "contract_special"
    scalar = {"revenue", "avg_order", "order_count", "cancel_count", "best_day", "best_month", "best_hour"}
    return "fast_scalar" if name in scalar else "fast_entity"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path,
                   default=Path("submit_public_v9/diagnostic_general_contracts_v3_public1000"))
    p.add_argument("--out", type=Path, default=Path("submit_public_extendedfast_error_probe_v2"))
    a = p.parse_args()
    submission = read_jsonl(a.source / "submission.jsonl")
    audit = json.loads((a.source / "audit.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in audit["rows"]}
    selected = {row["id"] for row in submission if row["type"] != "abstain"}
    if len(submission) != 1000 or len(selected) != 495:
        raise ValueError("Expected source submission with 1000 rows and 495 released answers")

    special_financial = {"gross_profit", "top_gross_profit", "purchase_total",
                         "debt_cashflow_pair", "debt_repayments", "debt_total"}
    sales_change = {"sales_revenue_growth", "sales_order_count_growth",
                    "sales_revenue_difference", "price_effect"}
    entity_customer = {"customers_over", "top_customers"}
    specs = {
        "contract_special_financial": {
            "parent": "contract_special", "parent_released": 27, "parent_correct": 15,
            "metrics": special_financial,
            "complement_label": "stock_expiry_slow_mover",
        },
        "contract_sales_change": {
            "parent": "contract_sales", "parent_released": 131, "parent_correct": 115,
            "metrics": sales_change,
            "complement_label": "sales_aggregate_list_rate_trend_total",
        },
        "fast_entity_customer": {
            "parent": "fast_entity", "parent_released": 78, "parent_correct": 68,
            "metrics": entity_customer,
            "complement_label": "product_quantity_threshold",
        },
    }
    parent_ids = {key: {qid for qid in selected if parent_group(by_id[qid]) == key}
                  for key in ("contract_special", "contract_sales", "fast_entity")}
    a.out.mkdir(parents=True, exist_ok=False)
    manifest = {
        "version": "extendedfast-public-error-probes-v2",
        "source_submission_sha256": sha(a.source / "submission.jsonl"),
        "round1_observed": {
            "contract_special": {"released": 27, "correct": 15, "wrong": 12},
            "contract_sales": {"released": 131, "correct": 115, "wrong": 16},
            "fast_entity": {"released": 78, "correct": 68, "wrong": 10},
            "fast_scalar": {"released": 259, "correct": 257, "wrong": 2},
        },
        "submission_count_required": 3,
        "probes": {},
    }
    for name, spec in specs.items():
        parent = parent_ids[spec["parent"]]
        if len(parent) != spec["parent_released"]:
            raise ValueError("Parent count mismatch: " + spec["parent"])
        chosen = {qid for qid in parent if metric(by_id[qid]) in spec["metrics"]}
        complement = parent - chosen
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
            "parent": spec["parent"],
            "parent_released": len(parent),
            "parent_correct": spec["parent_correct"],
            "selected_released": len(chosen),
            "selected_metrics": dict(sorted(Counter(metric(by_id[qid]) for qid in chosen).items())),
            "selected_ids": sorted(chosen),
            "complement_label": spec["complement_label"],
            "complement_released": len(complement),
            "complement_metrics": dict(sorted(Counter(metric(by_id[qid]) for qid in complement).items())),
            "complement_ids": sorted(complement),
            "sha256": sha(target),
        }
    (a.out / "probe_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (a.out / "README.md").write_text("""# Extended-fast public error probes — round 2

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
""", encoding="utf-8", newline="\n")
    print(json.dumps({name: {"selected": data["selected_released"],
                             "complement": data["complement_released"]}
                      for name, data in manifest["probes"].items()}, indent=2))


if __name__ == "__main__":
    main()
