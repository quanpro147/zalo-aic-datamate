"""Mix verified teacher records with deterministic rehearsal for a new LoRA run."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unpack_sft import unpack


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows), encoding="utf-8")


def rank(row):
    return hashlib.sha256(("teacher-rehearsal-v1:" + row["source_id"] + ":" + row["record_id"]).encode()).hexdigest()


def choose(rows, limit):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["task"], row["business_id"])].append(row)
    for values in groups.values():
        values.sort(key=rank)
    selected = []
    while len(selected) < min(limit, len(rows)):
        moved = False
        for key in sorted(groups):
            if groups[key] and len(selected) < limit:
                selected.append(groups[key].pop(0)); moved = True
        if not moved:
            break
    return selected


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--teacher_sft", required=True, type=Path)
    parser.add_argument("--previous_packed", required=True, type=Path, nargs="+")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--rehearsal_ratio", type=int, default=3)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    new = read_jsonl(args.teacher_sft)
    if not new:
        raise ValueError("No verified teacher records")
    teachers = {row.get("provenance", {}).get("teacher") for row in new}
    if None in teachers or len(teachers) != 1:
        raise ValueError("Teacher records must name exactly one teacher")
    teacher = next(iter(teachers))
    restored = []
    for index, packed in enumerate(args.previous_packed):
        restored.extend(unpack(packed, args.out.parent / f"previous_{index:02d}_unpacked.jsonl"))
    old = choose(restored, len(new) * args.rehearsal_ratio)
    combined, ids = [], set()
    for row in new + old:
        if row["record_id"] in ids:
            continue
        ids.add(row["record_id"]); combined.append(row)
    per_source = Counter(row["source_id"] for row in combined)
    for row in combined:
        row["source_weight"] = 1 / per_source[row["source_id"]]
    write_jsonl(args.out, combined)
    manifest = {"version": "teacher-continuation-sft-v1", "teacher": teacher,
                "new_records": len(new), "rehearsal_records": len(old), "records": len(combined),
                "sources": len(per_source), "tasks": dict(Counter(row["task"] for row in combined)),
                "teacher_sft_sha256": sha(args.teacher_sft),
                "previous_packed_sha256": {str(path): sha(path) for path in args.previous_packed},
                "output_sha256": sha(args.out), "semantic_review_complete": False,
                "warning": "Test554 and train data are training sources; do not report them as unseen evaluation."}
    (args.out.parent / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
