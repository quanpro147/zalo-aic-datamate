"""Assemble the final continuation set with mandatory prior-teacher rehearsal."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from unpack_sft import unpack


FORBIDDEN_TEMPLATE_PATTERNS = (
    re.compile(r"\bif\s+1\s*==\s*1\s*:"),
    re.compile(r"\bif\s+0\s*==\s*0\s*:"),
    re.compile(r"\bif\s+True\s*:"),
)
PREFERRED_FAMILIES = {"pandas_schema", "sql_plan"}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows),
                    encoding="utf-8", newline="\n")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deterministic_rank(row: dict) -> str:
    return hashlib.sha256(("final-public-rehearsal-v1:" + row["source_id"] + ":" + row["record_id"]).encode()).hexdigest()


def choose_balanced(rows: list[dict], limit: int, excluded_records: set[str]) -> list[dict]:
    unique = {}
    for row in rows:
        if row["record_id"] not in excluded_records:
            unique.setdefault(row["record_id"], row)
    groups = defaultdict(list)
    for row in unique.values():
        groups[(row.get("task", "unknown"), row.get("business_id", "unknown"))].append(row)
    for values in groups.values():
        values.sort(key=deterministic_rank)
    selected = []
    while len(selected) < min(limit, len(unique)):
        moved = False
        for key in sorted(groups):
            if groups[key] and len(selected) < limit:
                selected.append(groups[key].pop(0)); moved = True
        if not moved:
            break
    return selected


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--new_teacher", type=Path, required=True)
    parser.add_argument("--prior_teacher", type=Path, required=True)
    parser.add_argument("--previous_packed", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rehearsal_ratio", type=int, default=3)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)

    new = read_jsonl(args.new_teacher)
    prior_teacher = read_jsonl(args.prior_teacher)
    if len(prior_teacher) != 74 or len({row["source_id"] for row in prior_teacher}) != 74:
        raise ValueError("Expected exactly 74 prior Codex teacher sources")
    if {row["source_id"] for row in new} & {row["source_id"] for row in prior_teacher}:
        raise ValueError("New public teacher sources overlap the prior 74 teacher sources")

    bad = []
    for row in new:
        code = row["messages"][-1]["content"]
        if any(pattern.search(code) for pattern in FORBIDDEN_TEMPLATE_PATTERNS):
            bad.append(row["record_id"])
    if bad:
        raise ValueError(f"Template-constant artifacts found: {bad[:10]}")

    restored = []
    scratch = args.out.parent / "rehearsal_restore"
    scratch.mkdir(parents=True, exist_ok=True)
    for index, package in enumerate(args.previous_packed):
        target = scratch / f"previous_{index:02d}.jsonl"
        restored.extend(unpack(package, target))

    mandatory = new + prior_teacher
    mandatory_ids = {row["record_id"] for row in mandatory}
    rehearsal_target = len(new) * args.rehearsal_ratio
    additional_count = max(0, rehearsal_target - len(prior_teacher))
    additional = choose_balanced(restored, additional_count, mandatory_ids)
    combined = mandatory + additional
    if len({row["record_id"] for row in combined}) != len(combined):
        raise ValueError("Duplicate record IDs in final continuation")

    per_source = Counter(row["source_id"] for row in combined)
    for row in combined:
        row["source_weight"] = 1.0 / per_source[row["source_id"]]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.out, combined)
    new_families = Counter(row.get("provenance", {}).get("family", "unknown") for row in new)
    preferred = sum(count for family, count in new_families.items() if family in PREFERRED_FAMILIES)
    manifest = {
        "version": "final-public-continuation-sft-v1",
        "teacher": "openai-codex-consensus-curation-v1 + prior Codex teacher + deterministic rehearsal",
        "parent_run": "lora_v2_a100_20261111_131000_934426",
        "parent_checkpoint": "adapter_final (checkpoint-0019 weights)",
        "public_baseline": 0.621,
        "release_gate": "keep only if public policy-current score >= 0.621",
        "new_records": len(new),
        "new_sources": len({row["source_id"] for row in new}),
        "new_family_records": dict(new_families),
        "new_preferred_sql_pandas_records": preferred,
        "prior_teacher_records_mandatory": len(prior_teacher),
        "prior_teacher_sources_mandatory": len({row["source_id"] for row in prior_teacher}),
        "additional_rehearsal_records": len(additional),
        "total_rehearsal_records": len(prior_teacher) + len(additional),
        "records": len(combined),
        "sources": len(per_source),
        "tasks": dict(Counter(row.get("task", "unknown") for row in combined)),
        "new_teacher_sha256": sha(args.new_teacher),
        "prior_teacher_sha256": sha(args.prior_teacher),
        "previous_packed_sha256": {str(path): sha(path) for path in args.previous_packed},
        "output_sha256": sha(args.out),
        "learning_rate": 2e-5,
        "epochs": 1,
        "forbidden_template_artifacts": 0,
        "semantic_review_complete": False,
        "warning": "Public questions in this dataset are training data, not unseen evaluation.",
    }
    (args.out.parent / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
